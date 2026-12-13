"""New bins get a virtual sensor so they can be simulated; a physical device replaces it. Collectors have a zone."""
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.bins.models import Bin
from apps.core import factories as f
from apps.core.models import SystemSetting
from apps.households.models import HouseholdRegistration
from apps.households.registration import submit
from apps.iot.models import IoTDevice, SensorReading
from apps.zones.models import ZoneAssignment


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class VirtualSensorTests(TestCase):
    def setUp(self):
        cache.clear()
        self.zone = f.zone("VS zone")
        self.admin = f.user(Role.ADMIN)
        self.collector = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.collector, self.zone, "WASTE_COLLECTOR")
        self.api = client_for(self.admin)

    def approve_new_household(self):
        user = User.objects.create_user(username="newhh", password="x", role=Role.HOUSEHOLD, last_name="Keza")
        reg = submit(user, {"zone": self.zone, "address_line": "KG 1 St"})
        r = self.api.post(f"/api/household-registrations/{reg.id}/approve/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        reg.refresh_from_db()
        return reg.household

    def test_approved_household_bins_get_virtual_sensors_and_can_be_simulated(self):
        hh = self.approve_new_household()
        bins = list(hh.bins.all())
        self.assertEqual(len(bins), 2)
        for b in bins:
            d = b.iot_device
            self.assertEqual((d.mode, d.device_id, d.is_active), (IoTDevice.Mode.SIMULATED, f"VS-{b.code}", True))
            self.assertTrue(d.sensors.filter(sensor_type="ULTRASONIC").exists())
        perishable = next(b for b in bins if b.waste_type == "PERISHABLE")
        self.assertTrue(perishable.iot_device.sensors.filter(sensor_type="TEMPERATURE").exists())
        # the scenario simulator lists them and a run feeds the live platform
        overview = self.api.get("/api/iot/simulation/sensors/").data
        zone = next(z for z in overview["zones"] if z["id"] == self.zone.id)
        self.assertEqual(zone["virtual_sensors"], 2)
        r = self.api.post("/api/iot/simulation/run/", {"scope": "SELECTED_ZONES", "zones": [self.zone.id], "sensors": [
            {"device": perishable.iot_device.id, "actual_fill_percent": 100, "sensor_reading": "FULL"}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["results"][0]["outcome"], "FULL_BIN_DETECTED")
        self.assertTrue(SensorReading.objects.filter(device=perishable.iot_device).exists())
        perishable.refresh_from_db()
        self.assertEqual(perishable.fill_level_percent, 100)
        # the live-pipeline simulator works too
        r = self.api.post("/api/iot/simulate/", {"action": "reading", "bin": perishable.id, "fill_level": 40}, format="json")
        self.assertEqual(r.status_code, 201, r.content)

    def test_bins_created_by_hand_get_one_too(self):
        hh = f.household(self.zone)
        r = self.api.post("/api/bins/", {"category": "HOUSEHOLD", "household": hh.id, "waste_type": "PERISHABLE",
                                         "max_weight_kg": "40", "height_cm": "60"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(IoTDevice.objects.get(bin_id=r.data["id"]).mode, IoTDevice.Mode.SIMULATED)
        r = self.api.post(f"/api/households/{hh.id}/provision-bins/", {}, format="json")
        self.assertEqual(Bin.objects.filter(household=hh, iot_device__isnull=True).count(), 0)

    def test_physical_device_replaces_the_virtual_sensor(self):
        hh = self.approve_new_household()
        b = hh.bins.get(waste_type="PERISHABLE")
        virtual = b.iot_device
        wokwi = self.api.post("/api/iot/devices/", {"device_id": "WOKWI-1", "name": "Wokwi node", "bin": b.id, "mode": "SIMULATED",
                                                      "device_type": "HOUSEHOLD_BIN_NODE"}, format="json")
        self.assertEqual(wokwi.status_code, 201, wokwi.content)  # replaces the automatic virtual sensor
        conflict = self.api.post("/api/iot/devices/", {"device_id": "WOKWI-2", "name": "Another", "bin": b.id, "mode": "SIMULATED",
                                                         "device_type": "HOUSEHOLD_BIN_NODE"}, format="json")
        self.assertEqual(conflict.status_code, 400)  # an administrator's device is not replaced silently
        r = self.api.post("/api/iot/devices/", {"device_id": "ESP32-900", "name": "Real node", "bin": b.id, "mode": "PHYSICAL",
                                                "device_type": "HOUSEHOLD_BIN_NODE"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        virtual.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((virtual.bin_id, virtual.is_active), (None, False))
        self.assertEqual((b.iot_device.device_id, b.iot_device.mode), ("ESP32-900", IoTDevice.Mode.PHYSICAL))
        self.assertTrue(b.iot_device.sensors.filter(sensor_type="LOAD_CELL").exists())

    def test_setting_off_and_backfill_command(self):
        SystemSetting.objects.create(key="iot.auto_virtual_sensors", value="false", value_type="bool")
        hh = self.approve_new_household()
        self.assertEqual(Bin.objects.filter(household=hh, iot_device__isnull=True).count(), 2)
        SystemSetting.objects.filter(key="iot.auto_virtual_sensors").update(value="true")
        cache.clear()
        out = StringIO()
        call_command("ensure_virtual_sensors", stdout=out)
        self.assertIn("2 virtual sensor(s) created", out.getvalue())
        self.assertEqual(Bin.objects.filter(household=hh, iot_device__isnull=True).count(), 0)


class CollectorZoneTests(TestCase):
    def setUp(self):
        self.zone = f.zone("Collector zone")
        self.api = client_for(f.user(Role.ADMIN))

    def new_user(self, role, **extra):
        return self.api.post("/api/users/", {"username": f"u_{role.lower()}", "password": "Strong#Pass99", "role": role, **extra}, format="json")

    def test_collector_needs_a_zone_and_gets_an_assignment(self):
        r = self.new_user(Role.WASTE_COLLECTOR)
        self.assertEqual(r.status_code, 400)
        self.assertIn("zone", r.data)
        r = self.new_user(Role.WASTE_COLLECTOR, zone=self.zone.id)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["zone_names"], "Collector zone")
        self.assertTrue(ZoneAssignment.objects.filter(user_id=r.data["id"], zone=self.zone, assignment_role="WASTE_COLLECTOR", is_active=True).exists())

    def test_managers_get_the_zone_too_and_other_roles_ignore_it(self):
        r = self.new_user(Role.ZONE_MANAGER, zone=self.zone.id)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(ZoneAssignment.objects.filter(user_id=r.data["id"], assignment_role="ZONE_MANAGER").exists())
        r = self.new_user(Role.DRIVER, zone=self.zone.id)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(r.data["zone_names"])
        self.assertFalse(ZoneAssignment.objects.filter(user_id=r.data["id"]).exists())

    def test_waiting_requests_go_to_a_new_collector_of_the_zone(self):
        from apps.collections.models import CollectionRequest
        from apps.iot.services import ingest_telemetry

        _, b, _ = f.household_with_bins(self.zone)
        ingest_telemetry(f.telemetry(f.device(b), distance_cm=2, weight_kg=19))
        req = CollectionRequest.objects.get(bin=b)
        self.assertEqual(req.status, "PENDING")
        r = self.new_user(Role.WASTE_COLLECTOR, zone=self.zone.id)
        req.refresh_from_db()
        self.assertEqual((req.status, req.assigned_collector_id), ("ASSIGNED", r.data["id"]))

    def test_registration_approval_rejects_a_collector_of_another_zone(self):
        other = f.zone("Other")
        outsider = f.user(Role.WASTE_COLLECTOR)
        f.assign(outsider, other, "WASTE_COLLECTOR")
        user = User.objects.create_user(username="hh2", password="x", role=Role.HOUSEHOLD)
        reg = submit(user, {"zone": self.zone})
        r = self.api.post(f"/api/household-registrations/{reg.id}/approve/", {"collector": outsider.id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("collector", r.data)
        reg.refresh_from_db()
        self.assertEqual(reg.status, HouseholdRegistration.Status.PENDING)
