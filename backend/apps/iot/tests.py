from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import Role
from apps.bins.models import BinStatus
from apps.bins.services import compute_fill_level, compute_weight_utilization, derive_level_status
from apps.collections.models import CollectionRequest
from apps.core import factories as f
from apps.core.models import SystemSetting
from apps.iot.models import DeviceEvent, IoTDevice, SensorReading
from apps.iot.services import TopicInfo, check_heartbeats, dispatch_mqtt_message, ingest_telemetry
from apps.notifications.models import Notification


class MathTests(TestCase):
    def test_fill_level_formula_and_clamping(self):
        self.assertEqual(compute_fill_level(60, 30), Decimal("50.00"))
        self.assertEqual(compute_fill_level(60, 0), Decimal("100.00"))
        self.assertEqual(compute_fill_level(60, 75), Decimal("0.00"))  # distance beyond floor clamps to 0
        self.assertEqual(compute_fill_level(60, 9), Decimal("85.00"))

    def test_weight_utilization_is_separate_and_not_clamped(self):
        self.assertEqual(compute_weight_utilization(20, 40), Decimal("50.00"))
        self.assertEqual(compute_weight_utilization(44, 40), Decimal("110.00"))

    def test_status_thresholds(self):
        self.assertEqual(derive_level_status(0, 0), BinStatus.EMPTY)
        self.assertEqual(derive_level_status(30, 10), BinStatus.NORMAL)
        self.assertEqual(derive_level_status(50, 10), BinStatus.FILLING)
        self.assertEqual(derive_level_status(85, 10), BinStatus.ALMOST_FULL)
        self.assertEqual(derive_level_status(95, 10), BinStatus.FULL)
        # heavy waste: low volume but weight near capacity
        self.assertEqual(derive_level_status(40, 96), BinStatus.FULL)

    def test_thresholds_are_configurable(self):
        SystemSetting.objects.create(key="bin.threshold.full", value="90", value_type="decimal")
        self.assertEqual(derive_level_status(91, 0), BinStatus.FULL)

    def test_topic_parsing(self):
        info = TopicInfo.parse("ecosmart/zones/ZONE-000001/bins/BIN-000002/telemetry")
        self.assertEqual((info.zone_code, info.bin_code, info.kind), ("ZONE-000001", "BIN-000002", "telemetry"))
        self.assertIsNone(TopicInfo.parse("other/topic"))


class IngestionScenarioTests(TestCase):
    """Prompt §23 test scenarios 1-7."""

    def setUp(self):
        self.zone = f.zone("Kimironko A")
        self.collector = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.collector, self.zone, "WASTE_COLLECTOR")
        self.admin = f.user(Role.ADMIN)
        self.hh, self.perishable, self.non_perishable = f.household_with_bins(self.zone)
        self.device = f.device(self.perishable, "ESP32-T01")

    def send(self, **kw):
        return ingest_telemetry(f.telemetry(self.device, **kw))

    def test_1_empty_bin(self):
        result = self.send(distance_cm=60, weight_kg=0)
        self.assertTrue(result.accepted)
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.fill_level_percent, Decimal("0"))
        self.assertIn(self.perishable.status, {BinStatus.EMPTY, BinStatus.NORMAL})

    def test_2_partially_filled(self):
        self.send(distance_cm=30, weight_kg=8)
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.fill_level_percent, Decimal("50.00"))
        self.assertEqual(self.perishable.current_weight_kg, Decimal("8.00"))
        self.assertEqual(self.perishable.status, BinStatus.FILLING)

    def test_3_almost_full_notifies_household_once(self):
        self.send(distance_cm=9, weight_kg=15)
        self.send(distance_cm=8.5, weight_kg=15.2)
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.status, BinStatus.ALMOST_FULL)
        household_user = self.hh.primary_user
        self.assertEqual(Notification.objects.filter(recipient=household_user, title="Bin almost full").count(), 1)

    def test_4_full_bin_creates_exactly_one_request(self):
        for _ in range(5):
            result = self.send(distance_cm=2, weight_kg=20)
        self.assertEqual(CollectionRequest.objects.filter(bin=self.perishable).count(), 1)
        request = CollectionRequest.objects.get(bin=self.perishable)
        self.assertEqual(result.collection_request, request)
        self.assertEqual(request.assigned_collector, self.collector)  # auto-assigned
        self.assertEqual(request.status, CollectionRequest.Status.ASSIGNED)
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.status, BinStatus.COLLECTION_ASSIGNED)
        self.assertTrue(Notification.objects.filter(recipient=self.collector, title="New collection assignment").exists())

    def test_5_sensor_disconnected_goes_offline_after_threshold(self):
        self.send(distance_cm=30)
        self.device.refresh_from_db()
        self.assertEqual(self.device.connection_status, IoTDevice.ConnectionStatus.ONLINE)
        # one delayed message is not enough
        self.assertEqual(check_heartbeats(now=timezone.now() + timedelta(seconds=120)), [])
        changed = check_heartbeats(now=timezone.now() + timedelta(seconds=301))
        self.assertEqual(changed, [self.device])
        self.device.refresh_from_db()
        self.perishable.refresh_from_db()
        self.assertEqual(self.device.connection_status, IoTDevice.ConnectionStatus.OFFLINE)
        self.assertEqual(self.perishable.status, BinStatus.OFFLINE)
        self.assertTrue(DeviceEvent.objects.filter(device=self.device, event_type="OFFLINE").exists())
        self.assertTrue(Notification.objects.filter(recipient=self.admin, title="IoT device offline").exists())
        # coming back online restores the measured status
        self.send(distance_cm=30)
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.status, BinStatus.FILLING)

    def test_6_invalid_readings_rejected_or_flagged_without_requests(self):
        cases = [
            ({"distance_cm": -5}, SensorReading.Disposition.REJECTED),
            ({"distance_cm": 500}, SensorReading.Disposition.REJECTED),
            ({"fill_level": 140}, SensorReading.Disposition.REJECTED),
            ({"distance_cm": 1, "weight_kg": 90}, SensorReading.Disposition.FLAGGED),  # > 110% of 40 kg
            ({"weight_kg": -3}, SensorReading.Disposition.REJECTED),
            ({}, SensorReading.Disposition.REJECTED),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                result = self.send(**payload)
                self.assertFalse(result.accepted)
                self.assertEqual(result.disposition, expected)
        self.assertFalse(CollectionRequest.objects.exists())
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.status, BinStatus.EMPTY)

    def test_7_collection_completed_fresh_reading_sets_status(self):
        from apps.collections import services as cs
        from apps.transfers.services import record_transfer

        point = f.collection_point(self.zone)
        main = f.main_bin(point)
        self.send(distance_cm=1, weight_kg=22)
        req = CollectionRequest.objects.get(bin=self.perishable)
        cs.accept_request(req, self.collector)
        before_collection = timezone.now() - timedelta(seconds=2)
        cs.confirm_collection(req, self.collector, weight_kg=Decimal("21.5"))
        self.perishable.refresh_from_db()
        # emptied by the collector: 0 % at once, so the household can use it and no pickup is requested again
        self.assertEqual(self.perishable.status, BinStatus.EMPTY)
        self.assertEqual(self.perishable.fill_level_percent, Decimal("0"))
        self.assertEqual(self.perishable.current_weight_kg, Decimal("0"))
        # a reading measured BEFORE the collection (in flight) must not make the bin full again
        self.send(distance_cm=1, weight_kg=22, timestamp=before_collection)
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.fill_level_percent, Decimal("0"))
        self.assertFalse(CollectionRequest.objects.filter(bin=self.perishable, status__in=CollectionRequest.OPEN_STATUSES).exists())
        record_transfer(req, main, self.collector)
        req.refresh_from_db()
        self.assertEqual(req.status, CollectionRequest.Status.TRANSFERRED)
        self.send(distance_cm=58, weight_kg=0.4)  # fresh reading verifies the bin
        req.refresh_from_db()
        self.perishable.refresh_from_db()
        self.assertIsNotNone(req.verification_reading)
        self.assertEqual(req.status, CollectionRequest.Status.COMPLETED)
        self.assertEqual(self.perishable.status, BinStatus.EMPTY)

    def test_7b_bin_still_full_after_collection_is_reported(self):
        """The bin is shown empty after collection, but a fresh reading saying FULL is still detected."""
        from apps.collections import services as cs
        from apps.notifications.models import Notification

        self.send(distance_cm=1, weight_kg=22)
        req = CollectionRequest.objects.get(bin=self.perishable)
        cs.accept_request(req, self.collector)
        cs.confirm_collection(req, self.collector)
        self.send(distance_cm=1, weight_kg=22, timestamp=timezone.now() + timedelta(seconds=1))
        req.refresh_from_db()
        self.assertIsNotNone(req.verification_reading)
        self.assertTrue(Notification.objects.filter(title="Collection verification failed").exists())
        self.assertTrue(CollectionRequest.objects.filter(bin=self.perishable, status__in=CollectionRequest.OPEN_STATUSES).exists())


class IngestionSecurityTests(TestCase):
    def setUp(self):
        self.zone = f.zone()
        self.other_zone = f.zone()
        _, self.bin_a, self.bin_b = f.household_with_bins(self.zone)
        self.device = f.device(self.bin_a, "ESP32-S01")

    def test_unknown_device_rejected(self):
        payload = f.telemetry(self.device, distance_cm=30)
        payload["device_id"] = "ESP32-FAKE"
        result = ingest_telemetry(payload)
        self.assertFalse(result.accepted)
        self.assertTrue(DeviceEvent.objects.filter(claimed_device_id="ESP32-FAKE", event_type="AUTH_FAILURE").exists())

    def test_device_cannot_claim_another_bin_or_zone(self):
        for override in ({"bin_id": self.bin_b.code}, {"zone_id": self.other_zone.code}, {"waste_type": "NON_PERISHABLE"}):
            with self.subTest(override=override):
                result = ingest_telemetry(f.telemetry(self.device, distance_cm=30, **override))
                self.assertFalse(result.accepted)
                self.assertIn("assignment_mismatch", result.issues)
        self.assertFalse(SensorReading.objects.exists())

    def test_topic_must_match_registered_bin(self):
        topic = f"ecosmart/zones/{self.zone.code}/bins/{self.bin_b.code}/telemetry"
        import json

        result = dispatch_mqtt_message(topic, json.dumps(f.telemetry(self.device, distance_cm=30)).encode())
        self.assertFalse(result.accepted)
        self.assertIn("topic_bin", result.issues)

    def test_duplicate_message_id_ignored(self):
        payload = f.telemetry(self.device, distance_cm=30, message_id="abc")
        self.assertTrue(ingest_telemetry(payload).accepted)
        second = ingest_telemetry(payload)
        self.assertTrue(second.duplicate)
        self.assertEqual(SensorReading.objects.count(), 1)

    def test_out_of_order_reading_stored_but_not_applied(self):
        now = timezone.now()
        ingest_telemetry(f.telemetry(self.device, distance_cm=30, timestamp=now))
        old = ingest_telemetry(f.telemetry(self.device, distance_cm=1, timestamp=now - timedelta(minutes=10)))
        self.assertEqual(old.disposition, SensorReading.Disposition.OUT_OF_ORDER)
        self.bin_a.refresh_from_db()
        self.assertEqual(self.bin_a.fill_level_percent, Decimal("50.00"))

    def test_same_second_readings_with_different_ids_are_both_applied(self):
        """Regression (found in the live MQTT run): two readings in the same second were treated as out of order."""
        ts = timezone.now().replace(microsecond=0)
        ingest_telemetry(f.telemetry(self.device, distance_cm=60, timestamp=ts, message_id="a"))
        second = ingest_telemetry(f.telemetry(self.device, distance_cm=30, timestamp=ts, message_id="b"))
        self.assertEqual(second.disposition, SensorReading.Disposition.ACCEPTED)
        self.bin_a.refresh_from_db()
        self.assertEqual(self.bin_a.fill_level_percent, Decimal("50.00"))

    def test_last_will_does_not_mark_device_online_or_offline(self):
        import json

        from apps.iot.services import ingest_status

        topic = f"ecosmart/zones/{self.zone.code}/bins/{self.bin_a.code}/status"
        result = ingest_status(json.dumps({"device_id": self.device.device_id, "device_status": "OFFLINE", "reason": "LWT"}), topic)
        self.assertEqual(result.disposition, "LWT")
        self.device.refresh_from_db()
        self.assertEqual(self.device.connection_status, IoTDevice.ConnectionStatus.NEVER_SEEN)
        self.assertTrue(DeviceEvent.objects.filter(device=self.device, message__icontains="last will").exists())

    def test_invalid_json(self):
        result = ingest_telemetry(b"{not json")
        self.assertEqual(result.issues, ["invalid_json"])


class SolarAndSimulatorTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        self.zone = f.zone()
        self.hh, self.perishable, self.non_perishable = f.household_with_bins(self.zone)
        self.device = f.device(self.perishable)
        self.admin = f.user(Role.ADMIN)
        self.api = APIClient()
        self.api.force_authenticate(self.admin)

    def test_solar_power_fields_are_stored_from_telemetry(self):
        r = ingest_telemetry(f.telemetry(self.device, fill_level=40, power_source="SOLAR", battery_percentage=12,
                                         battery_voltage=3.41, solar_voltage=0.0, charging=False, power_mode="SAVER"))
        self.assertTrue(r.accepted, r.issues)
        self.device.refresh_from_db()
        self.assertEqual(self.device.power_source, "SOLAR")
        self.assertEqual(self.device.solar_voltage, Decimal("0.00"))
        self.assertIs(self.device.is_charging, False)
        self.assertEqual(self.device.power_mode, "SAVER")
        self.assertEqual(r.reading.solar_voltage, Decimal("0"))
        # low battery on a solar node that is not charging -> alert mentions the panel
        alert = Notification.objects.filter(title="Device alert: LOW_BATTERY").first()
        self.assertIn("solar panel", alert.message)

    def test_simulated_full_reading_creates_collection_request(self):
        r = self.api.post("/api/iot/simulate/", {"action": "reading", "bin": self.perishable.id, "fill_level": 97,
                                                 "battery_percentage": 70, "solar_voltage": 5.8, "temperature_c": 27}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["disposition"], "ACCEPTED")
        self.assertIsNotNone(r.data["collection_request"])
        self.assertTrue(CollectionRequest.objects.filter(bin=self.perishable).exists())
        reading = SensorReading.objects.get(bin=self.perishable)
        self.assertEqual(reading.source, SensorReading.Source.MANUAL)
        self.assertIs(reading.is_charging, True)  # 5.8 V > 4.5 V

    def test_simulated_sensor_error_is_rejected(self):
        r = self.api.post("/api/iot/simulate/", {"action": "reading", "bin": self.perishable.id, "sensor_error": True}, format="json")
        self.assertEqual(r.data["disposition"], "REJECTED")

    def test_history_zone_and_offline(self):
        r = self.api.post("/api/iot/simulate/", {"action": "history", "bin": self.perishable.id, "from_fill": 5, "to_fill": 60,
                                                 "hours": 12, "count": 6}, format="json")
        self.assertEqual(r.data["readings_created"], 6)
        self.assertEqual(SensorReading.objects.filter(bin=self.perishable).count(), 6)
        f.device(self.non_perishable)
        r = self.api.post("/api/iot/simulate/", {"action": "zone", "zone": self.zone.id, "min_fill": 10, "max_fill": 20}, format="json")
        self.assertEqual(r.data["readings_created"], 2)
        r = self.api.post("/api/iot/simulate/", {"action": "offline", "bin": self.perishable.id}, format="json")
        self.assertEqual(r.data["connection_status"], "OFFLINE")
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.status, BinStatus.OFFLINE)

    def test_simulator_permissions_and_scope(self):
        from rest_framework.test import APIClient

        collector = APIClient()
        collector.force_authenticate(f.user(Role.WASTE_COLLECTOR))
        self.assertEqual(collector.post("/api/iot/simulate/", {"bin": self.perishable.id, "fill_level": 50}, format="json").status_code, 403)
        manager = f.user(Role.ZONE_MANAGER)
        f.assign(manager, f.zone(), "ZONE_MANAGER")  # a different zone
        mc = APIClient()
        mc.force_authenticate(manager)
        self.assertEqual(mc.post("/api/iot/simulate/", {"bin": self.perishable.id, "fill_level": 50}, format="json").status_code, 404)
        SystemSetting.objects.create(key="iot.simulator_enabled", value="false", value_type="bool")
        self.assertEqual(self.api.post("/api/iot/simulate/", {"bin": self.perishable.id, "fill_level": 50}, format="json").status_code, 403)


class LedTrafficLightTests(TestCase):
    """Bin LED: GREEN below the yellow threshold, YELLOW below red, RED from red, OFF when not online."""

    def setUp(self):
        from rest_framework.test import APIClient

        self.zone = f.zone("LED zone")
        self.admin = f.user(Role.ADMIN)
        self.staff = f.user(Role.PLATFORM_STAFF)
        _hh, self.bin, _np = f.household_with_bins(self.zone)
        self.device = f.device(self.bin, "ESP32-LED")
        self.client = APIClient()

    def led_of(self, fill):
        from apps.bins.models import Bin

        Bin.objects.filter(pk=self.bin.pk).update(fill_level_percent=Decimal(fill))
        IoTDevice.objects.filter(pk=self.device.pk).update(connection_status=IoTDevice.ConnectionStatus.ONLINE)
        self.client.force_authenticate(self.admin)
        rows = self.client.get("/api/iot/devices/", {"search": "ESP32-LED"}).json()["results"]
        return rows[0]["led"]

    def test_default_colours(self):
        from apps.bins.services import led_colour

        self.assertEqual(led_colour(Decimal("79.9"), (Decimal("80"), Decimal("95"))), "GREEN")
        self.assertEqual(led_colour(Decimal("80"), (Decimal("80"), Decimal("95"))), "YELLOW")
        self.assertEqual(led_colour(Decimal("95"), (Decimal("80"), Decimal("95"))), "RED")
        self.assertEqual(led_colour(None), "OFF")
        self.assertEqual(self.led_of("40"), "GREEN")
        self.assertEqual(self.led_of("85"), "YELLOW")
        self.assertEqual(self.led_of("97"), "RED")

    def test_offline_device_led_is_off(self):
        self.client.force_authenticate(self.admin)
        row = self.client.get("/api/iot/devices/", {"search": "ESP32-LED"}).json()["results"][0]
        self.assertEqual(row["connection_status"], "NEVER_SEEN")
        self.assertEqual(row["led"], "OFF")

    def test_admin_changes_thresholds(self):
        self.client.force_authenticate(self.admin)
        r = self.client.post("/api/iot/devices/led-thresholds/", {"yellow_percent": 50, "red_percent": 75}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["mqtt_enabled"])  # tests run without a broker
        self.assertEqual(SystemSetting.objects.get(key="iot.led.red_percent").value, "75.00")
        got = self.client.get("/api/iot/devices/led-thresholds/").json()
        self.assertEqual((Decimal(got["yellow_percent"]), Decimal(got["red_percent"])), (Decimal("50"), Decimal("75")))
        self.assertEqual(self.led_of("60"), "YELLOW")
        self.assertEqual(self.led_of("76"), "RED")

    def test_thresholds_are_validated_and_admin_only(self):
        self.client.force_authenticate(self.admin)
        r = self.client.post("/api/iot/devices/led-thresholds/", {"yellow_percent": 90, "red_percent": 80}, format="json")
        self.assertEqual(r.status_code, 400)
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.get("/api/iot/devices/led-thresholds/").status_code, 200)
        r = self.client.post("/api/iot/devices/led-thresholds/", {"yellow_percent": 50, "red_percent": 75}, format="json")
        self.assertEqual(r.status_code, 403)
