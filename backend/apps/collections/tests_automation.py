"""Automatic workflow: no supervisor action needed between a full sensor and the collector / truck."""
from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role
from apps.collections import automation
from apps.collections import services as cs
from apps.collections.models import CollectionRequest, CollectionTask, MainBinCollectionRequest
from apps.core import factories as f
from apps.core import scheduler
from apps.iot.services import ingest_telemetry
from apps.notifications.models import Notification
from apps.transfers.services import record_transfer
from apps.vehicles.models import Vehicle

S = CollectionRequest.Status


class CollectorAutomationTests(TestCase):
    def setUp(self):
        self.zone = f.zone()
        self.c1 = f.user(Role.WASTE_COLLECTOR)
        self.c2 = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.c1, self.zone, "WASTE_COLLECTOR")
        self.manager = f.user(Role.ZONE_MANAGER)
        f.assign(self.manager, self.zone, "ZONE_MANAGER")
        self.hh, self.perishable, _ = f.household_with_bins(self.zone)
        self.device = f.device(self.perishable)
        self.main = f.main_bin(f.collection_point(self.zone))

    def full(self):
        ingest_telemetry(f.telemetry(self.device, distance_cm=2, weight_kg=19))
        return CollectionRequest.objects.get(bin=self.perishable)

    def test_full_sensor_notifies_the_assigned_collector(self):
        req = self.full()
        self.assertEqual(req.status, S.ASSIGNED)
        self.assertEqual(req.assigned_collector, self.c1)
        note = Notification.objects.get(recipient=self.c1, title="New collection assignment")
        self.assertIn(self.hh.name, note.message)

    def test_decline_is_reassigned_automatically(self):
        f.assign(self.c2, self.zone, "WASTE_COLLECTOR")
        req = self.full()
        first = req.assigned_collector
        cs.decline_request(req, first, "Truck broke down")
        req.refresh_from_db()
        self.assertEqual(req.status, S.ASSIGNED)
        self.assertNotEqual(req.assigned_collector, first)
        self.assertTrue(Notification.objects.filter(recipient=req.assigned_collector, title="New collection assignment").exists())
        self.assertTrue(Notification.objects.filter(recipient=first, title="Collection task re-assigned").exists())

    def test_decline_with_nobody_left_waits_and_alerts_supervisors(self):
        req = self.full()
        cs.decline_request(req, self.c1, "Sick")
        req.refresh_from_db()
        self.assertEqual(req.status, S.PENDING)
        self.assertTrue(Notification.objects.filter(recipient=self.manager, title="Collection request needs a collector").exists())
        automation.assign_pending()  # the decliner is not asked again
        req.refresh_from_db()
        self.assertEqual(req.status, S.PENDING)

    def test_waiting_request_goes_out_when_a_collector_joins_the_zone(self):
        empty_zone = f.zone()
        hh, b, _ = f.household_with_bins(empty_zone)
        ingest_telemetry(f.telemetry(f.device(b), distance_cm=2, weight_kg=19))
        req = CollectionRequest.objects.get(bin=b)
        self.assertEqual(req.status, S.PENDING)
        admin = APIClient()
        admin.force_authenticate(f.user(Role.ADMIN))
        r = admin.post("/api/zone-assignments/", {"zone": empty_zone.id, "user": self.c2.id, "assignment_role": "WASTE_COLLECTOR"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        req.refresh_from_db()
        self.assertEqual((req.status, req.assigned_collector), (S.ASSIGNED, self.c2))

    def test_unaccepted_task_reminded_then_reassigned(self):
        f.assign(self.c2, self.zone, "WASTE_COLLECTOR")
        req = self.full()
        first = req.assigned_collector
        CollectionRequest.objects.filter(pk=req.pk).update(assigned_at=timezone.now() - timedelta(minutes=35))
        automation.run_automation()
        self.assertTrue(Notification.objects.filter(recipient=first, title="Reminder: please accept your collection task").exists())
        req.refresh_from_db()
        self.assertEqual(req.assigned_collector, first)
        CollectionRequest.objects.filter(pk=req.pk).update(assigned_at=timezone.now() - timedelta(minutes=65))
        automation.run_automation()
        req.refresh_from_db()
        self.assertNotEqual(req.assigned_collector, first)
        self.assertTrue(req.tasks.filter(collector=first, status=CollectionTask.Status.REASSIGNED).exists())

    def test_transfer_reminder_and_auto_complete(self):
        req = self.full()
        cs.accept_request(req, self.c1)
        cs.confirm_collection(req, self.c1, weight_kg="15")
        CollectionRequest.objects.filter(pk=req.pk).update(collected_at=timezone.now() - timedelta(hours=4))
        automation.run_automation()
        self.assertTrue(Notification.objects.filter(recipient=self.c1, title="Reminder: transfer the collected waste").exists())
        req.refresh_from_db()
        record_transfer(req, self.main, self.c1)
        CollectionRequest.objects.filter(pk=req.pk).update(transferred_at=timezone.now() - timedelta(hours=7))
        automation.run_automation()  # no verification reading arrived (sensor offline)
        req.refresh_from_db()
        self.assertEqual(req.status, S.COMPLETED)

    def test_delayed_request_escalated_to_urgent(self):
        req = self.full()
        CollectionRequest.objects.filter(pk=req.pk).update(deadline=timezone.now() - timedelta(minutes=1), priority="NORMAL")
        cs.flag_delayed_requests()
        req.refresh_from_db()
        self.assertTrue(req.is_delayed)
        self.assertEqual(req.priority, "URGENT")
        self.assertTrue(Notification.objects.filter(recipient=self.c1, title="Collection priority changed").exists())


class TruckAutomationTests(TestCase):
    def setUp(self):
        self.zone = f.zone()
        self.bin_manager = f.user(Role.MAIN_BIN_MANAGER)
        self.main = f.main_bin(f.collection_point(self.zone, manager=self.bin_manager), max_weight_kg="500")
        self.device = f.device(self.main, "ESP32-MAIN-A")

    def test_full_main_bin_dispatches_truck_and_driver(self):
        far_truck, _ = f.vehicle_with_driver(f.zone(), capacity="3000")
        truck, driver = f.vehicle_with_driver(self.zone, capacity="3000")
        ingest_telemetry(f.telemetry(self.device, distance_cm=5, weight_kg=480))
        mbr = MainBinCollectionRequest.objects.get()
        self.assertEqual(mbr.status, "ASSIGNED")
        self.assertEqual((mbr.vehicle, mbr.driver), (truck, driver))  # home-zone truck preferred
        self.assertTrue(Notification.objects.filter(recipient=driver, title="New truck assignment").exists())
        truck.refresh_from_db()
        self.assertEqual(truck.status, Vehicle.Status.ASSIGNED)
        far_truck.refresh_from_db()
        self.assertEqual(far_truck.status, Vehicle.Status.AVAILABLE)

    def test_waits_for_a_truck_then_dispatches_when_one_is_free(self):
        busy, _ = f.vehicle_with_driver(self.zone, capacity="3000")
        Vehicle.objects.filter(pk=busy.pk).update(status=Vehicle.Status.MAINTENANCE)
        ingest_telemetry(f.telemetry(self.device, distance_cm=5, weight_kg=480))
        mbr = MainBinCollectionRequest.objects.get()
        self.assertEqual(mbr.status, "TRUCK_REQUESTED")
        self.assertTrue(Notification.objects.filter(recipient=self.bin_manager, title="No truck available").exists())
        Vehicle.objects.filter(pk=busy.pk).update(status=Vehicle.Status.AVAILABLE)
        automation.run_automation()
        mbr.refresh_from_db()
        self.assertEqual(mbr.status, "ASSIGNED")

    def test_truck_too_small_is_skipped(self):
        f.vehicle_with_driver(self.zone, capacity="100")
        ingest_telemetry(f.telemetry(self.device, distance_cm=5, weight_kg=480))
        self.assertEqual(MainBinCollectionRequest.objects.get().status, "TRUCK_REQUESTED")


class SchedulerTests(TestCase):
    def test_starts_only_in_the_serving_runserver_process(self):
        with mock.patch.object(scheduler.sys, "argv", ["manage.py", "runserver"]), mock.patch.dict(scheduler.os.environ, {"RUN_MAIN": "true"}, clear=False):
            self.assertTrue(scheduler.should_start())
        with mock.patch.object(scheduler.sys, "argv", ["manage.py", "runserver"]), mock.patch.dict(scheduler.os.environ, {"RUN_MAIN": ""}, clear=False):
            self.assertFalse(scheduler.should_start())  # auto-reloader parent
        with mock.patch.object(scheduler.sys, "argv", ["manage.py", "migrate"]):
            self.assertFalse(scheduler.should_start())
        with mock.patch.object(scheduler.sys, "argv", ["gunicorn"]), mock.patch.dict(scheduler.os.environ, {"ECOSMART_SCHEDULER": "1"}):
            self.assertTrue(scheduler.should_start())


class BinCollectorAssignmentTests(TestCase):
    """Full bin -> the bin's responsible collector (a collector of the bin's zone) first, then the zone's collectors,
    then supervisors. Collectors only take bins of zones they work in."""

    def setUp(self):
        self.zone_a, self.zone_b = f.zone(), f.zone()
        self.zone_collector = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.zone_collector, self.zone_a, "WASTE_COLLECTOR")
        self.bin_collector = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.bin_collector, self.zone_a, "WASTE_COLLECTOR")
        self.outsider = f.user(Role.WASTE_COLLECTOR)  # works in zone B only
        f.assign(self.outsider, self.zone_b, "WASTE_COLLECTOR")
        self.manager = f.user(Role.ZONE_MANAGER)
        f.assign(self.manager, self.zone_a, "ZONE_MANAGER")
        self.admin = f.user(Role.ADMIN)
        self.api = APIClient()
        self.api.force_authenticate(self.admin)
        self.hh, self.b1, self.b2 = f.household_with_bins(self.zone_a)

    def fill(self, bin_obj):
        device = getattr(bin_obj, "iot_device", None) or f.device(bin_obj)
        ingest_telemetry(f.telemetry(device, distance_cm=2, weight_kg=19))
        return CollectionRequest.objects.get(bin=bin_obj, status__in=CollectionRequest.OPEN_STATUSES)

    def test_bin_collector_gets_the_request_and_is_notified(self):
        self.b1.assigned_collector = self.bin_collector
        self.b1.save()
        req = self.fill(self.b1)
        self.assertEqual((req.status, req.assigned_collector), (S.ASSIGNED, self.bin_collector))
        self.assertTrue(Notification.objects.filter(recipient=self.bin_collector, title="New collection assignment").exists())
        self.assertFalse(Notification.objects.filter(recipient=self.zone_collector, title="New collection assignment").exists())
        self.assertTrue(CollectionTask.objects.get(request=req).auto_assigned)

    def test_without_bin_collector_the_zone_collector_takes_it(self):
        self.assertEqual(self.fill(self.b2).assigned_collector, self.zone_collector)

    def test_collector_must_work_in_the_bins_zone(self):
        r = self.api.patch(f"/api/bins/{self.b1.id}/", {"assigned_collector": self.outsider.id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("does not work in", str(r.data))
        r = self.api.post(f"/api/households/{self.hh.id}/assign-collector/", {"collector": self.outsider.id}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api.post("/api/bins/assign-collector/", {"bins": [self.b1.id], "collector": self.outsider.id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.b1.refresh_from_db()
        self.assertIsNone(self.b1.assigned_collector)

    def test_one_collector_many_bins_and_zones(self):
        f.assign(self.outsider, self.zone_a, "WASTE_COLLECTOR")  # now works in zone A and zone B
        _, b_other, _ = f.household_with_bins(self.zone_b)
        r = self.api.post("/api/bins/assign-collector/", {"bins": [self.b1.id, self.b2.id, b_other.id], "collector": self.outsider.id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data["updated"], 3)
        self.assertEqual(self.fill(self.b1).assigned_collector, self.outsider)
        self.assertEqual(self.fill(b_other).assigned_collector, self.outsider)
        c = APIClient()
        c.force_authenticate(self.outsider)
        codes = {b["code"] for b in c.get("/api/bins/", {"category": "HOUSEHOLD"}).data["results"]}
        self.assertTrue({self.b1.code, b_other.code} <= codes)

    def test_collector_pickers_list_only_the_zones_collectors(self):
        ids = {u["id"] for u in self.api.get("/api/users/", {"role": "WASTE_COLLECTOR", "zone": self.zone_a.id}).data["results"]}
        self.assertEqual(ids, {self.zone_collector.id, self.bin_collector.id})

    def test_nobody_responsible_alerts_admins_then_a_zone_collector_takes_it(self):
        empty = f.zone()
        _, lonely, _ = f.household_with_bins(empty)
        req = self.fill(lonely)
        self.assertEqual(req.status, S.PENDING)
        note = Notification.objects.get(recipient=self.admin, title="Collection request needs a collector")
        self.assertIn(lonely.code, note.message)
        r = self.api.post("/api/zone-assignments/", {"zone": empty.id, "user": self.bin_collector.id, "assignment_role": "WASTE_COLLECTOR"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        req.refresh_from_db()
        self.assertEqual((req.status, req.assigned_collector), (S.ASSIGNED, self.bin_collector))
        r = self.api.patch(f"/api/bins/{lonely.id}/", {"assigned_collector": self.bin_collector.id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data["assigned_collector_name"], self.bin_collector.display_name)

    def test_household_action_sets_both_bins(self):
        r = self.api.post(f"/api/households/{self.hh.id}/assign-collector/", {"collector": self.bin_collector.id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.b1.refresh_from_db()
        self.b2.refresh_from_db()
        self.assertEqual((self.b1.assigned_collector, self.b2.assigned_collector), (self.bin_collector, self.bin_collector))
        self.api.post(f"/api/households/{self.hh.id}/assign-collector/", {"collector": None}, format="json")
        self.b1.refresh_from_db()
        self.assertIsNone(self.b1.assigned_collector)

    def test_leaving_the_zone_releases_the_bins(self):
        self.b1.assigned_collector = self.bin_collector
        self.b1.save()
        assignment = self.bin_collector.zone_assignments.get(zone=self.zone_a)
        r = self.api.post(f"/api/zone-assignments/{assignment.id}/end/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.b1.refresh_from_db()
        self.assertIsNone(self.b1.assigned_collector)
        self.assertEqual(self.fill(self.b1).assigned_collector, self.zone_collector)

    def test_bin_collector_without_zone_any_more_is_skipped(self):
        self.b1.assigned_collector = self.bin_collector
        self.b1.save()
        self.bin_collector.zone_assignments.update(is_active=False)  # e.g. ended outside the API
        self.assertEqual(self.fill(self.b1).assigned_collector, self.zone_collector)

    def test_decline_by_bin_collector_falls_back_to_zone(self):
        self.b1.assigned_collector = self.bin_collector
        self.b1.save()
        req = self.fill(self.b1)
        cs.decline_request(req, self.bin_collector, "Sick")
        req.refresh_from_db()
        self.assertEqual(req.assigned_collector, self.zone_collector)

    def test_inactive_bin_collector_is_skipped(self):
        self.bin_collector.is_active = False
        self.bin_collector.save()
        self.b1.assigned_collector = self.bin_collector
        self.b1.save()
        self.assertEqual(self.fill(self.b1).assigned_collector, self.zone_collector)

    def test_validation(self):
        household_user = f.user(Role.HOUSEHOLD)
        r = self.api.patch(f"/api/bins/{self.b1.id}/", {"assigned_collector": household_user.id}, format="json")
        self.assertEqual(r.status_code, 400)
        main = f.main_bin(f.collection_point(self.zone_a))
        r = self.api.patch(f"/api/bins/{main.id}/", {"assigned_collector": self.bin_collector.id}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api.post("/api/bins/assign-collector/", {"bins": [main.id], "collector": self.bin_collector.id}, format="json")
        self.assertEqual(r.status_code, 400)
        c = APIClient()
        c.force_authenticate(self.manager)
        r = c.post(f"/api/households/{self.hh.id}/assign-collector/", {"collector": self.bin_collector.id}, format="json")
        self.assertEqual(r.status_code, 403)  # administrators only

    def test_manual_assignment_needs_a_collector_of_the_zone(self):
        self.b1.assigned_collector = self.bin_collector
        self.b1.save()
        req = cs.ensure_collection_request(self.b1, created_by=self.admin)
        req.refresh_from_db()
        self.assertEqual(req.assigned_collector, self.bin_collector)
        from apps.core.exceptions import BusinessRuleError

        with self.assertRaises(BusinessRuleError):
            cs.assign_collector(req, self.outsider, actor=self.admin)  # works in another zone
