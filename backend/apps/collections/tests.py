from decimal import Decimal

from django.test import TestCase

from apps.accounts.models import Role
from apps.bins.models import BinStatus, WasteType
from apps.collections import services as cs
from apps.collections.models import CollectionRequest, MainBinCollectionRequest
from apps.core import factories as f
from apps.core.models import SystemSetting
from apps.core.exceptions import BusinessRuleError
from apps.iot.services import ingest_telemetry
from apps.notifications.models import Notification
from apps.reports import services as reports
from apps.transfers.services import record_transfer
from apps.vehicles.models import Vehicle


class HouseholdWorkflowTests(TestCase):
    def setUp(self):
        self.zone = f.zone()
        self.collector = f.user(Role.WASTE_COLLECTOR)
        self.other_collector = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.collector, self.zone, "WASTE_COLLECTOR")
        self.manager = f.user(Role.ZONE_MANAGER)
        f.assign(self.manager, self.zone, "ZONE_MANAGER")
        self.hh, self.perishable, self.non_perishable = f.household_with_bins(self.zone)
        self.device = f.device(self.perishable)
        self.point = f.collection_point(self.zone)
        self.main_p = f.main_bin(self.point, WasteType.PERISHABLE)
        self.main_np = f.main_bin(self.point, WasteType.NON_PERISHABLE)

    def full_request(self):
        ingest_telemetry(f.telemetry(self.device, distance_cm=2, weight_kg=19))
        return CollectionRequest.objects.get(bin=self.perishable)

    def test_only_assigned_collector_can_act(self):
        req = self.full_request()
        with self.assertRaises(BusinessRuleError):
            cs.accept_request(req, self.other_collector)

    def test_cannot_skip_states(self):
        req = self.full_request()
        with self.assertRaises(BusinessRuleError):
            cs.confirm_collection(req, self.collector)  # not accepted yet
        with self.assertRaises(BusinessRuleError):
            record_transfer(req, self.main_p, self.collector)  # not collected yet

    def test_offline_confirmation_is_idempotent(self):
        req = self.full_request()
        cs.accept_request(req, self.collector)
        first = cs.confirm_collection(req, self.collector, weight_kg="18", client_event_id="evt-1")
        again = cs.confirm_collection(req, self.collector, weight_kg="18", client_event_id="evt-1")
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(first.weight_kg, Decimal("18"))

    def test_qr_mismatch_rejected(self):
        req = self.full_request()
        cs.accept_request(req, self.collector)
        with self.assertRaises(BusinessRuleError):
            cs.confirm_collection(req, self.collector, qr_code=self.non_perishable.code)

    def test_transfer_validates_category_and_capacity(self):
        req = self.full_request()
        cs.accept_request(req, self.collector)
        cs.confirm_collection(req, self.collector, weight_kg="18")
        with self.assertRaisesMessage(BusinessRuleError, "category mismatch"):
            record_transfer(req, self.main_np, self.collector)
        with self.assertRaises(BusinessRuleError):
            record_transfer(req, self.main_p, self.collector, weight_kg="40")  # far more than collected
        transfer = record_transfer(req, self.main_p, self.collector, client_event_id="t-1")
        self.assertEqual(record_transfer(req, self.main_p, self.collector, client_event_id="t-1").pk, transfer.pk)
        self.main_p.refresh_from_db()
        self.assertEqual(self.main_p.ledger_weight_kg, Decimal("18.00"))

    def test_cancel_restores_measured_status_and_allows_new_request(self):
        req = self.full_request()
        cs.cancel_request(req, self.manager, "Duplicate report")
        self.perishable.refresh_from_db()
        self.assertEqual(self.perishable.status, BinStatus.FULL)
        ingest_telemetry(f.telemetry(self.device, distance_cm=1, weight_kg=19))
        self.assertEqual(CollectionRequest.objects.filter(bin=self.perishable).count(), 2)

    def test_no_double_counting_in_reports(self):
        req = self.full_request()
        cs.accept_request(req, self.collector)
        cs.confirm_collection(req, self.collector, weight_kg="18")
        record_transfer(req, self.main_p, self.collector)
        summary = reports.waste_summary()
        self.assertEqual(summary["total_collected_kg"], Decimal("18.00"))
        self.assertEqual(summary["transferred_to_main_bins_kg"], Decimal("18.00"))
        recon = reports.reconciliation()
        self.assertEqual(recon["collected_not_transferred_kg"], Decimal("0"))


class MainBinWorkflowTests(TestCase):
    def setUp(self):
        self.zone = f.zone()
        self.bin_manager = f.user(Role.MAIN_BIN_MANAGER)
        self.admin = f.user(Role.ADMIN)
        self.point = f.collection_point(self.zone, manager=self.bin_manager)
        self.main = f.main_bin(self.point, max_weight_kg="500", height_cm="150")
        self.device = f.device(self.main, "ESP32-MAIN")
        self.vehicle, self.driver = f.vehicle_with_driver(self.zone, capacity="3000")
        self.facility = f.facility()
        # this class tests the manual dispatch flow; automatic dispatch is covered in tests_automation.py
        SystemSetting.objects.create(key="collection.auto_dispatch_trucks", value="false", value_type="bool")

    def test_full_main_bin_workflow(self):
        ingest_telemetry(f.telemetry(self.device, distance_cm=5, weight_kg=480))
        ingest_telemetry(f.telemetry(self.device, distance_cm=4, weight_kg=481))
        self.assertEqual(MainBinCollectionRequest.objects.count(), 1)
        mbr = MainBinCollectionRequest.objects.get()
        self.assertEqual(mbr.status, "PENDING")
        self.assertTrue(Notification.objects.filter(recipient=self.bin_manager, title="Main bin full").exists())
        # trucks are not dispatched without an operational decision
        with self.assertRaises(BusinessRuleError):
            cs.assign_truck(mbr, self.vehicle, self.driver, self.admin)
        cs.request_truck(mbr, self.bin_manager)
        cs.assign_truck(mbr, self.vehicle, self.driver, self.admin)
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.status, Vehicle.Status.ASSIGNED)
        self.assertTrue(Notification.objects.filter(recipient=self.driver, title="New truck assignment").exists())
        cs.driver_accept(mbr, self.driver)
        cs.driver_depart(mbr, self.driver)
        cs.confirm_pickup(mbr, self.driver, pickup_weight_kg="470")
        self.main.refresh_from_db()
        self.assertEqual(self.main.status, BinStatus.EMPTY)  # the truck emptied it: shown at 0 % right away
        self.assertEqual(self.main.fill_level_percent, Decimal("0"))
        self.assertEqual(self.main.current_weight_kg, Decimal("0"))
        cs.confirm_delivery(mbr, self.driver, self.facility)
        mbr.refresh_from_db()
        self.vehicle.refresh_from_db()
        self.assertEqual(mbr.status, "COMPLETED")
        self.assertEqual(mbr.delivered_weight_kg, Decimal("470.00"))
        self.assertEqual(self.vehicle.status, Vehicle.Status.AVAILABLE)

    def test_vehicle_capacity_enforced(self):
        small, small_driver = f.vehicle_with_driver(self.zone, capacity="300")
        ingest_telemetry(f.telemetry(self.device, distance_cm=5, weight_kg=480))
        mbr = MainBinCollectionRequest.objects.get()
        cs.request_truck(mbr, self.bin_manager)
        with self.assertRaisesMessage(BusinessRuleError, "capacity"):
            cs.assign_truck(mbr, small, small_driver, self.admin)

    def test_driver_must_be_assigned_to_vehicle(self):
        _, other_driver = f.vehicle_with_driver(self.zone)
        ingest_telemetry(f.telemetry(self.device, distance_cm=5, weight_kg=480))
        mbr = MainBinCollectionRequest.objects.get()
        cs.request_truck(mbr, self.bin_manager)
        with self.assertRaises(BusinessRuleError):
            cs.assign_truck(mbr, self.vehicle, other_driver, self.admin)
