"""Virtual sensor scenario simulator: the four scenarios, scope selection, dedupe, persistence, validation."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.utils import timezone
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Role
from apps.bins.models import Bin
from apps.collections.models import CollectionRequest
from apps.core import factories as f
from apps.core.models import SystemSetting
from apps.iot.models import (
    BinCondition, IoTDevice, SensorDetection, SensorReading, SimulationOutcome as O, SimulationResult, SimulationRun,
    SimulationSession, VirtualSensorState,
)
from apps.iot import scenarios
from apps.iot.scenarios import classify, condition_for, reported_fill
from apps.iot.services import ingest_telemetry
from apps.notifications.models import Notification

RUN = "/api/iot/simulation/run/"
FULL, NOT_FULL = SensorDetection.FULL.value, SensorDetection.NOT_FULL.value


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class RuleTests(TestCase):
    def test_condition_bands(self):
        self.assertEqual(condition_for(0), BinCondition.EMPTY)
        self.assertEqual(condition_for(1), BinCondition.PARTIALLY_FILLED)
        self.assertEqual(condition_for("79.99"), BinCondition.PARTIALLY_FILLED)
        self.assertEqual(condition_for(80), BinCondition.NEARLY_FULL)
        self.assertEqual(condition_for(99), BinCondition.NEARLY_FULL)
        self.assertEqual(condition_for(100), BinCondition.FULL)

    def test_truth_table(self):
        self.assertEqual(classify(100, FULL), O.FULL_BIN_DETECTED)
        self.assertEqual(classify(100, NOT_FULL), O.MISSED_DETECTION)
        self.assertEqual(classify(60, FULL), O.FALSE_POSITIVE)
        self.assertEqual(classify(95, FULL), O.FALSE_POSITIVE)  # nearly full is still NOT FULL
        self.assertEqual(classify(0, FULL), O.FALSE_POSITIVE)
        self.assertEqual(classify(30, NOT_FULL), O.NORMAL_OPERATION)


class ScenarioApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.zone_a, self.zone_b, self.zone_empty = f.zone("Zone A"), f.zone("Zone B"), f.zone("Zone Empty")
        self.admin = f.user(Role.ADMIN)
        self.manager_a = f.user(Role.ZONE_MANAGER)
        f.assign(self.manager_a, self.zone_a, "ZONE_MANAGER")
        self.collector_a = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.collector_a, self.zone_a, "WASTE_COLLECTOR")
        _, self.a1, self.a2 = f.household_with_bins(self.zone_a)
        _, self.b1, _ = f.household_with_bins(self.zone_b)
        self.dev_a1, self.dev_a2, self.dev_b1 = f.device(self.a1, "SIM-A1"), f.device(self.a2, "SIM-A2"), f.device(self.b1, "SIM-B1")
        point = f.collection_point(self.zone_a)
        self.physical = f.device(f.main_bin(point), "HW-A9", mode=IoTDevice.Mode.PHYSICAL)
        self.c = client_for(self.admin)

    def run_sim(self, *sensors, scope="SELECTED_ZONES", zones=None, client=None, expect=201, platform=False):
        body = {"scope": scope, "apply_to_platform": platform,
                "sensors": [{"device": d.id, "actual_fill_percent": p, "sensor_reading": r} for d, p, r in sensors]}
        if zones is not None:
            body["zones"] = [z.id for z in zones]
        elif scope == "SELECTED_ZONES":
            body["zones"] = sorted({d.bin.zone_id for d, _, _ in sensors})
        r = (client or self.c).post(RUN, body, format="json")
        self.assertEqual(r.status_code, expect, r.content)
        return r.data

    def result_for(self, data, device):
        return next(x for x in data["results"] if x["device"] == device.id)

    # ---- the four scenarios -------------------------------------------------------------
    def test_scenario_1_full_bin_full_sensor_notifies(self):
        data = self.run_sim((self.dev_a1, 100, FULL))
        res = self.result_for(data, self.dev_a1)
        self.assertEqual(res["outcome"], O.FULL_BIN_DETECTED)
        self.assertEqual(res["notification_status"], "SENT")
        self.assertEqual(res["zone"], self.zone_a.id)
        self.assertEqual(res["bin_code"], self.a1.code)
        self.assertEqual(data["full_bin_alerts"], 1)
        self.assertEqual(data["correct_detections"], 1)
        notes = Notification.objects.filter(dedupe_key__startswith="sim:full_bin_detected:")
        recipients = set(notes.values_list("recipient_id", flat=True))
        self.assertTrue({self.admin.id, self.manager_a.id, self.collector_a.id} <= recipients)
        self.assertTrue(all(n.title.startswith("[Simulation]") and n.related_device_id == self.dev_a1.id for n in notes))
        state = VirtualSensorState.objects.get(device=self.dev_a1)
        self.assertEqual((state.sensor_reading, state.last_outcome), (FULL, O.FULL_BIN_DETECTED))

    def test_scenario_2_full_bin_missed_by_sensor(self):
        data = self.run_sim((self.dev_a1, 100, NOT_FULL))
        res = self.result_for(data, self.dev_a1)
        self.assertEqual(res["outcome"], O.MISSED_DETECTION)
        self.assertEqual(res["notification_status"], "NONE")
        self.assertIn("Sensor detection error", res["message"])
        self.assertEqual(data["missed_detections"], 1)
        self.assertEqual(data["correct_detections"], 0)
        self.assertFalse(Notification.objects.filter(dedupe_key__startswith="sim:").exists())

    def test_scenario_3_false_positive_notifies_supervisors(self):
        data = self.run_sim((self.dev_a1, 45, FULL))
        res = self.result_for(data, self.dev_a1)
        self.assertEqual((res["outcome"], res["actual_condition"]), (O.FALSE_POSITIVE, BinCondition.PARTIALLY_FILLED))
        self.assertEqual(res["notification_status"], "SENT")
        notes = Notification.objects.filter(dedupe_key__startswith="sim:false_positive:")
        recipients = set(notes.values_list("recipient_id", flat=True))
        self.assertTrue({self.admin.id, self.manager_a.id} <= recipients)
        self.assertNotIn(self.collector_a.id, recipients)
        self.assertFalse(Notification.objects.filter(dedupe_key__startswith="sim:full_bin").exists())

    def test_scenario_4_normal_operation(self):
        data = self.run_sim((self.dev_a1, 30, NOT_FULL))
        res = self.result_for(data, self.dev_a1)
        self.assertEqual((res["outcome"], res["notification_status"]), (O.NORMAL_OPERATION, "NONE"))
        self.assertEqual(data["normal_operations"], 1)
        self.assertFalse(Notification.objects.filter(dedupe_key__startswith="sim:").exists())

    def test_all_four_scenarios_in_one_run(self):
        _, a3, a4 = f.household_with_bins(self.zone_a)
        d3, d4 = f.device(a3, "SIM-A3"), f.device(a4, "SIM-A4")
        data = self.run_sim((self.dev_a1, 100, FULL), (self.dev_a2, 100, NOT_FULL), (d3, 90, FULL), (d4, 0, NOT_FULL))
        self.assertEqual([data[k] for k in ("full_bin_alerts", "missed_detections", "false_positives", "normal_operations", "correct_detections")],
                         [1, 1, 1, 1, 2])

    # ---- scope ----------------------------------------------------------------------------
    def test_all_zones_runs_every_virtual_sensor_and_skips_physical(self):
        VirtualSensorState.objects.create(device=self.dev_b1, actual_fill_percent=100, sensor_reading=FULL)
        data = self.run_sim((self.dev_a1, 100, NOT_FULL), scope="ALL_ZONES")
        self.assertEqual(data["sensors_simulated"], 3)  # A1, A2, B1; not the physical HW-A9
        self.assertNotIn(self.physical.id, [r["device"] for r in data["results"]])
        self.assertEqual(data["zones_simulated"], 2)
        self.assertEqual(self.result_for(data, self.dev_b1)["outcome"], O.FULL_BIN_DETECTED)  # saved configuration used
        self.assertEqual(self.result_for(data, self.dev_a2)["outcome"], O.NORMAL_OPERATION)  # default 0 % / NOT FULL
        empty = next(z for z in data["zone_breakdown"] if z["zone"] == self.zone_empty.id)
        self.assertEqual(empty["sensors"], 0)
        self.assertEqual(SimulationRun.objects.get(pk=data["id"]).scope, "ALL_ZONES")

    def test_multiple_selected_zones_without_sensor_list_runs_all_their_sensors(self):
        data = self.run_sim(zones=[self.zone_a, self.zone_b])
        self.assertEqual({r["device"] for r in data["results"]}, {self.dev_a1.id, self.dev_a2.id, self.dev_b1.id})

    def test_one_sensor_and_multiple_sensors(self):
        self.assertEqual(self.run_sim((self.dev_a2, 10, NOT_FULL))["sensors_simulated"], 1)
        data = self.run_sim((self.dev_a1, 100, FULL), (self.dev_b1, 50, NOT_FULL))
        self.assertEqual(data["sensors_simulated"], 2)
        self.assertEqual(data["zones_simulated"], 2)

    def test_zone_without_sensors_is_rejected_alone_and_reported_with_others(self):
        r = self.c.post(RUN, {"scope": "SELECTED_ZONES", "zones": [self.zone_empty.id], "apply_to_platform": False}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("no virtual sensors", str(r.data).lower())
        data = self.run_sim(zones=[self.zone_empty, self.zone_b])
        self.assertEqual(data["sensors_simulated"], 1)
        self.assertEqual({z["zone"]: z["sensors"] for z in data["zone_breakdown"]}, {self.zone_empty.id: 0, self.zone_b.id: 1})

    # ---- dedupe & persistence ---------------------------------------------------------------
    def test_repeated_runs_keep_records_but_do_not_repeat_notifications(self):
        first = self.run_sim((self.dev_a1, 100, FULL))
        sent = Notification.objects.count()
        second = self.run_sim((self.dev_a1, 100, FULL))
        self.assertEqual(Notification.objects.count(), sent)
        self.assertEqual(self.result_for(second, self.dev_a1)["notification_status"], "SUPPRESSED")
        self.assertEqual(second["notifications_suppressed"], 1)
        self.assertEqual(SimulationResult.objects.filter(device=self.dev_a1).count(), 2)
        self.assertNotEqual(first["code"], second["code"])
        # the condition clears, then returns: that is a new event and is notified again
        self.run_sim((self.dev_a1, 20, NOT_FULL))
        third = self.run_sim((self.dev_a1, 100, FULL))
        self.assertEqual(self.result_for(third, self.dev_a1)["notification_status"], "SENT")
        self.assertGreater(Notification.objects.count(), sent)

    def test_false_positive_with_changed_level_but_same_condition_is_not_renotified(self):
        self.run_sim((self.dev_a1, 40, FULL))
        n = Notification.objects.count()
        data = self.run_sim((self.dev_a1, 60, FULL))
        self.assertEqual(self.result_for(data, self.dev_a1)["notification_status"], "SUPPRESSED")
        self.assertEqual(Notification.objects.count(), n)

    def test_reset_clears_state_and_allows_new_alert(self):
        self.run_sim((self.dev_a1, 100, FULL))
        n = Notification.objects.count()
        r = self.c.post("/api/iot/simulation/reset/", {}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["reset"], 1)
        self.assertFalse(VirtualSensorState.objects.exists())
        self.assertEqual(SimulationResult.objects.count(), 1)  # history kept
        overview = self.c.get("/api/iot/simulation/sensors/").data
        sensor = next(s for z in overview["zones"] for s in z["sensors"] if s["id"] == self.dev_a1.id)
        self.assertEqual((sensor["last_outcome"], sensor["actual_fill_percent"], sensor["sensor_reading"]), ("", "0", NOT_FULL))
        self.run_sim((self.dev_a1, 100, FULL))
        self.assertGreater(Notification.objects.count(), n)

    def test_virtual_runs_never_touch_real_telemetry(self):
        reading = ingest_telemetry(f.telemetry(self.dev_a1, distance_cm=30, weight_kg=5))
        self.assertTrue(reading.accepted)
        self.a1.refresh_from_db()
        before = (self.a1.fill_level_percent, self.a1.status, self.a1.current_weight_kg)
        readings, requests = SensorReading.objects.count(), CollectionRequest.objects.count()
        self.run_sim((self.dev_a1, 100, FULL), (self.dev_a2, 100, FULL))
        self.a1.refresh_from_db()
        self.assertEqual((self.a1.fill_level_percent, self.a1.status, self.a1.current_weight_kg), before)
        self.assertEqual(SensorReading.objects.count(), readings)
        self.assertEqual(CollectionRequest.objects.count(), requests)
        self.assertEqual(Bin.objects.get(pk=self.a2.pk).fill_level_percent, Decimal("0"))

    # ---- validation & permissions -------------------------------------------------------------
    def test_validation_errors(self):
        bad = [
            {"scope": "SELECTED_ZONES", "zones": [], "sensors": []},
            {"scope": "NOPE"},
            {"scope": "ALL_ZONES", "sensors": [{"device": self.dev_a1.id, "actual_fill_percent": 150, "sensor_reading": FULL}]},
            {"scope": "ALL_ZONES", "sensors": [{"device": self.dev_a1.id, "actual_fill_percent": 50}]},
            {"scope": "ALL_ZONES", "sensors": [{"device": self.dev_a1.id, "actual_fill_percent": 50, "sensor_reading": "MAYBE"}]},
            {"scope": "ALL_ZONES", "sensors": [{"device": self.dev_a1.id, "actual_fill_percent": 50, "actual_condition": "FULL", "sensor_reading": FULL}]},
            {"scope": "ALL_ZONES", "sensors": [{"device": self.dev_a1.id, "sensor_reading": FULL}]},
            {"scope": "ALL_ZONES", "sensors": [{"device": self.dev_a1.id, "actual_fill_percent": 5, "sensor_reading": FULL}] * 2},
            {"scope": "ALL_ZONES", "sensors": [{"device": self.physical.id, "actual_fill_percent": 5, "sensor_reading": FULL}]},
            {"scope": "SELECTED_ZONES", "zones": [self.zone_b.id], "sensors": [{"device": self.dev_a1.id, "actual_fill_percent": 5, "sensor_reading": FULL}]},
            {"scope": "SELECTED_ZONES", "zones": [999999]},
        ]
        for body in bad:
            r = self.c.post(RUN, body, format="json")
            self.assertEqual(r.status_code, 400, (body, r.content))
        self.assertFalse(SimulationRun.objects.exists())

    def test_condition_only_uses_band_default(self):
        r = self.c.post(RUN, {"scope": "SELECTED_ZONES", "zones": [self.zone_a.id], "apply_to_platform": False,
                              "sensors": [{"device": self.dev_a1.id, "actual_condition": "NEARLY_FULL", "sensor_reading": FULL}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        res = r.data["results"][0]
        self.assertEqual((res["actual_fill_percent"], res["outcome"]), ("90.00", O.FALSE_POSITIVE))

    def test_permissions_scope_and_disabled_setting(self):
        household = f.user(Role.HOUSEHOLD)
        self.assertEqual(client_for(household).post(RUN, {"scope": "ALL_ZONES"}, format="json").status_code, 403)
        self.assertEqual(client_for(household).get("/api/iot/simulation/results/").status_code, 403)
        manager = client_for(self.manager_a)
        r = manager.post(RUN, {"scope": "SELECTED_ZONES", "zones": [self.zone_b.id]}, format="json")
        self.assertEqual(r.status_code, 400)  # zone B is not theirs
        data = self.run_sim(scope="ALL_ZONES", client=manager)
        self.assertEqual({x["device"] for x in data["results"]}, {self.dev_a1.id, self.dev_a2.id})
        SystemSetting.objects.create(key="iot.simulator_enabled", value="false", value_type="bool")
        self.assertEqual(self.c.post(RUN, {"scope": "ALL_ZONES"}, format="json").status_code, 403)
        self.assertEqual(self.c.get("/api/iot/simulation/results/").status_code, 200)  # history still readable

    def test_history_filters_and_run_detail(self):
        self.run_sim((self.dev_a1, 100, FULL), (self.dev_b1, 100, NOT_FULL))
        self.run_sim((self.dev_a1, 100, FULL))
        h = self.c.get("/api/iot/simulation/results/").data
        self.assertEqual(h["count"], 3)
        get = lambda **p: self.c.get("/api/iot/simulation/results/", p).data["count"]
        self.assertEqual(get(outcome="MISSED_DETECTION"), 1)
        self.assertEqual(get(zone=self.zone_a.id), 2)
        self.assertEqual(get(device=self.dev_b1.id), 1)
        self.assertEqual(get(notification_status="SUPPRESSED"), 1)
        self.assertEqual(get(scope="SELECTED_ZONES"), 3)
        self.assertEqual(get(scope="ALL_ZONES"), 0)
        today = h["results"][0]["created_at"][:10]
        self.assertEqual(get(date_from=today, date_to=today), 3)
        self.assertEqual(get(date_to="2000-01-01"), 0)
        self.assertEqual(self.c.get("/api/iot/simulation/results/", {"outcome": "BOGUS"}).status_code, 400)
        # zone manager only sees their zone's history
        self.assertEqual(client_for(self.manager_a).get("/api/iot/simulation/results/").data["count"], 2)
        runs = self.c.get("/api/iot/simulation/runs/").data
        self.assertEqual(runs["count"], 2)
        detail = self.c.get(f"/api/iot/simulation/runs/{runs['results'][-1]['id']}/").data
        self.assertEqual(len(detail["results"]), 2)

    def test_overview_lists_zones_sensors_and_physical_flag(self):
        data = self.c.get("/api/iot/simulation/sensors/").data
        zones = {z["id"]: z for z in data["zones"]}
        self.assertEqual((zones[self.zone_a.id]["virtual_sensors"], zones[self.zone_a.id]["physical_sensors"]), (2, 1))
        self.assertEqual(zones[self.zone_empty.id]["sensors"], [])
        hw = next(s for s in zones[self.zone_a.id]["sensors"] if s["id"] == self.physical.id)
        self.assertFalse(hw["eligible"])
        self.assertEqual([c["value"] for c in data["conditions"]], ["EMPTY", "PARTIALLY_FILLED", "NEARLY_FULL", "FULL"])

    def test_dashboard_page_renders(self):
        self.client.force_login(self.admin)
        r = self.client.get("/simulator/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Simulate All Zones")
        self.assertContains(r, "Simulate Selected Zones")


class _Base(ScenarioApiTests):
    """Same fixtures as ScenarioApiTests, without re-running its tests."""


for _name in [n for n in dir(ScenarioApiTests) if n.startswith("test_")]:
    setattr(_Base, _name, None)


class PlatformFeedTests(_Base):
    """With the platform feed on, virtual sensors behave like real nodes for the rest of the platform."""

    def test_reported_level_follows_the_sensor(self):
        self.assertEqual(reported_fill(40, FULL), Decimal("100"))      # false positive: platform believes it is full
        self.assertEqual(reported_fill(100, NOT_FULL), Decimal("94"))  # missed: capped below the 95 % FULL threshold
        self.assertEqual(reported_fill(37, NOT_FULL), Decimal("37"))   # correct sensor: real level

    def test_readings_update_bins_devices_and_create_collection_requests(self):
        readings = SensorReading.objects.count()
        data = self.run_sim((self.dev_a1, 100, FULL), (self.dev_a2, 100, NOT_FULL), platform=True)
        self.assertTrue(data["applied_to_platform"])
        self.assertEqual(SensorReading.objects.count(), readings + 2)
        r = SensorReading.objects.filter(device=self.dev_a1).latest("recorded_at")
        self.assertEqual((r.source, r.disposition), ("MANUAL", "ACCEPTED"))
        self.dev_a1.refresh_from_db()
        self.assertEqual(self.dev_a1.connection_status, IoTDevice.ConnectionStatus.ONLINE)
        full = self.result_for(data, self.dev_a1)
        self.assertEqual((full["reported_fill_percent"], full["reading_disposition"]), ("100.00", "ACCEPTED"))
        self.assertTrue(full["collection_request_code"])
        self.assertTrue(CollectionRequest.objects.filter(bin=self.a1).exists())
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.fill_level_percent, Decimal("100.00"))
        missed = self.result_for(data, self.dev_a2)  # the platform does not see the full bin
        self.assertFalse(CollectionRequest.objects.filter(bin=self.a2).exists())
        self.assertEqual(missed["bin_status_after"], "ALMOST_FULL")
        self.assertFalse(missed["collection_request_code"])

    def test_false_positive_raises_a_needless_collection_request(self):
        self.run_sim((self.dev_a1, 30, FULL), platform=True)
        self.assertTrue(CollectionRequest.objects.filter(bin=self.a1).exists())

    def test_sandbox_mode_leaves_platform_untouched(self):
        readings = SensorReading.objects.count()
        data = self.run_sim((self.dev_a1, 100, FULL), platform=False)
        self.assertFalse(data["applied_to_platform"])
        self.assertIsNone(self.result_for(data, self.dev_a1)["reported_fill_percent"])
        self.assertEqual(SensorReading.objects.count(), readings)
        self.dev_a1.refresh_from_db()
        self.assertEqual(self.dev_a1.connection_status, IoTDevice.ConnectionStatus.NEVER_SEEN)

    def test_api_default_applies_to_platform(self):
        r = self.c.post(RUN, {"scope": "SELECTED_ZONES", "zones": [self.zone_b.id]}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.data["applied_to_platform"])
        self.assertTrue(SensorReading.objects.filter(device=self.dev_b1).exists())


@mock.patch("apps.iot.scenarios._spawn")
class SessionTests(_Base):
    def start(self, expect=201, **extra):
        body = {"scope": "SELECTED_ZONES", "zones": [self.zone_a.id], "interval_seconds": 5, "duration_minutes": 15, "fill_step": 10,
                "sensors": [{"device": self.dev_a1.id, "actual_fill_percent": 70, "sensor_reading": NOT_FULL},
                            {"device": self.dev_a2.id, "actual_fill_percent": 80, "sensor_reading": FULL}]}
        body.update(extra)
        r = self.c.post("/api/iot/simulation/session/start/", body, format="json")
        self.assertEqual(r.status_code, expect, r.content)
        return r.data

    def test_start_runs_first_cycle_and_spawns_worker(self, spawn):
        data = self.start()
        s = data["session"]
        self.assertEqual((s["status"], s["cycles"], s["sensors"], s["interval_seconds"]), ("RUNNING", 1, 2, 5))
        self.assertIsNotNone(s["ends_at"])
        self.assertEqual(data["run"]["trigger"], "CONTINUOUS")
        spawn.assert_called_once_with(s["id"])
        self.assertEqual(self.c.get("/api/iot/simulation/session/").data["session"]["id"], s["id"])

    def test_cycles_raise_actual_level_and_reach_missed_detection(self, spawn):
        self.start()
        session = SimulationSession.objects.get()
        for _ in range(3):  # 70 -> 80 -> 90 -> 100
            run = scenarios.session_cycle(session)
        res = {r.device_id: r for r in run.results.all()}
        self.assertEqual(res[self.dev_a1.id].actual_fill_percent, Decimal("100.00"))
        self.assertEqual(res[self.dev_a1.id].outcome, O.MISSED_DETECTION)
        self.assertEqual(res[self.dev_a2.id].outcome, O.FULL_BIN_DETECTED)
        session.refresh_from_db()
        self.assertEqual(session.cycles, 4)
        self.assertEqual(SensorReading.objects.filter(device=self.dev_a1).count(), 4)

    def test_progression_from_empty_and_fresh_start_after_collection(self, spawn):
        """Start from empty, +10 % per cycle, working sensor: 0, 10, 20 ... 100 % -> request; collected -> 0 again."""
        from apps.collections import services as cs

        data = self.start(sensors=[{"device": self.dev_a1.id}], start_from_empty=True, follow_level=True, apply_to_platform=True)
        self.assertEqual(self.result_for(data["run"], self.dev_a1)["actual_fill_percent"], "0.00")
        session = SimulationSession.objects.get()
        levels = []
        for _ in range(10):
            run = scenarios.session_cycle(session)
            levels.append(run.results.get(device=self.dev_a1).actual_fill_percent)
        self.assertEqual(levels, [Decimal(p) for p in range(10, 101, 10)])
        last = run.results.get(device=self.dev_a1)
        self.assertEqual((last.sensor_reading, last.outcome), (FULL, O.FULL_BIN_DETECTED))  # sensor follows the level
        req = CollectionRequest.objects.get(bin=self.a1, status__in=CollectionRequest.OPEN_STATUSES)
        scenarios.session_cycle(session)  # stays full while waiting for the collector
        self.assertEqual(VirtualSensorState.objects.get(device=self.dev_a1).actual_fill_percent, Decimal("100"))

        if req.status == "PENDING":
            cs.assign_collector(req, self.collector_a)
        cs.accept_request(req, self.collector_a)
        with self.captureOnCommitCallbacks(execute=True):
            cs.confirm_collection(req, self.collector_a)
        self.assertEqual(VirtualSensorState.objects.get(device=self.dev_a1).actual_fill_percent, Decimal("0"))
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.fill_level_percent, Decimal("0"))
        run = scenarios.session_cycle(session)  # fresh start: 10 %, no new request
        self.assertEqual(run.results.get(device=self.dev_a1).actual_fill_percent, Decimal("10.00"))
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.fill_level_percent, Decimal("10.00"))
        self.assertFalse(CollectionRequest.objects.filter(bin=self.a1, status__in=CollectionRequest.OPEN_STATUSES).exists())

    def test_only_one_session_and_stop(self, spawn):
        self.start()
        self.start(expect=400)
        r = client_for(self.manager_a).post("/api/iot/simulation/session/stop/", {}, format="json")
        self.assertEqual(r.status_code, 403)  # not theirs, not an administrator
        r = self.c.post("/api/iot/simulation/session/stop/", {}, format="json")
        self.assertEqual(r.data["session"]["status"], "STOPPED")
        self.assertEqual(self.c.post("/api/iot/simulation/session/stop/", {}, format="json").status_code, 400)
        self.start()  # a new one can start

    def test_reset_is_blocked_while_running(self, spawn):
        self.start()
        self.assertEqual(self.c.post("/api/iot/simulation/reset/", {}, format="json").status_code, 400)

    def test_session_left_by_a_stopped_server_is_closed(self, spawn):
        self.start()
        SimulationSession.objects.update(last_cycle_at=timezone.now() - timedelta(minutes=10))
        s = self.c.get("/api/iot/simulation/session/").data["session"]
        self.assertEqual(s["status"], "FAILED")
        self.assertIn("Interrupted", s["error"])

    def test_worker_loop_completes_at_end_of_duration(self, spawn):
        self.start(duration_minutes=5)
        SimulationSession.objects.update(ends_at=timezone.now() - timedelta(seconds=1))
        with mock.patch("apps.iot.scenarios.time.sleep"), mock.patch("django.db.connections.close_all"):
            scenarios._session_loop(SimulationSession.objects.get().pk)
        self.assertEqual(SimulationSession.objects.get().status, "COMPLETED")

    def test_worker_loop_runs_cycles_until_stopped(self, spawn):
        self.start(duration_minutes=0)
        pk = SimulationSession.objects.get().pk
        calls = {"n": 0}

        def fake_sleep(_):
            calls["n"] += 1
            if calls["n"] == 3:
                SimulationSession.objects.filter(pk=pk).update(status="STOPPED")

        with mock.patch("apps.iot.scenarios.time.sleep", fake_sleep), mock.patch("django.db.connections.close_all"):
            scenarios._session_loop(pk)
        self.assertEqual(SimulationSession.objects.get().cycles, 3)  # first cycle + 2 background cycles

    def test_validation(self, spawn):
        self.start(expect=400, interval_seconds=1)
        self.start(expect=400, duration_minutes=7)
        self.start(expect=400, fill_step=-5)
        self.assertFalse(SimulationSession.objects.exists())
