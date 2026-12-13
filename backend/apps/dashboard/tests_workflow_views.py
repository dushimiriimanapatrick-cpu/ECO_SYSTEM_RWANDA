"""What households and drivers see once a collection / truck trip is finished."""
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Role
from apps.collections import services as cs
from apps.collections.models import MainBinCollectionRequest, Trigger
from apps.core import factories as f
from apps.core.models import SystemSetting
from apps.dashboard.resources import resources_for
from apps.iot.models import VirtualSensorState
from apps.iot.services import ingest_telemetry


class HouseholdAfterCollectionTests(TestCase):
    def setUp(self):
        self.zone = f.zone()
        self.collector = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.collector, self.zone, "WASTE_COLLECTOR")
        self.hh, self.perishable, _ = f.household_with_bins(self.zone)
        self.device = f.device(self.perishable)
        self.client = APIClient()
        self.client.force_authenticate(self.hh.primary_user)

    def _summary(self):
        return self.client.get("/api/dashboard/summary/").json()

    def test_collected_request_leaves_current_list_and_bin_is_empty(self):
        VirtualSensorState.objects.create(device=self.device, actual_fill_percent=Decimal("98"), sensor_reading="FULL")
        ingest_telemetry(f.telemetry(self.device, distance_cm=1, weight_kg=20))
        d = self._summary()
        self.assertEqual(len(d["open_requests"]), 1)
        req = cs.ensure_collection_request(self.perishable)  # the open one (deduplicated)
        cs.accept_request(req, self.collector)
        cs.start_request(req, self.collector)
        with self.captureOnCommitCallbacks(execute=True):  # runs the "bin emptied" device notification
            cs.confirm_collection(req, self.collector)

        d = self._summary()
        self.assertEqual(d["open_requests"], [])  # only the current request is listed
        self.assertEqual([r["code"] for r in d["recent_collections"]], [req.code])  # tracker shows "Collected"
        self.assertEqual(d["recent_collections"][0]["status"], "COLLECTED")
        b = next(b for b in d["bins"] if b["id"] == self.perishable.id)
        self.assertEqual(Decimal(b["fill_level_percent"]), Decimal("0"))
        self.assertEqual(b["status"], "EMPTY")
        self.assertIsNone(b["open_request"])
        # the web simulator's virtual sensor was reset too, so it does not report the bin full again
        self.assertEqual(VirtualSensorState.objects.get(device=self.device).actual_fill_percent, Decimal("0"))
        # web: the household's "collection requests" page only lists the open request; history has the record
        cfg = resources_for(self.hh.primary_user)["collection-requests"]
        self.assertEqual(cfg["fixed_params"], {"open": "1"})
        self.assertEqual(self.client.get("/api/collections/requests/", {"open": "1"}).json()["count"], 0)
        self.assertEqual(self.client.get("/api/collections/records/").json()["count"], 1)


class DriverCompletedAssignmentTests(TestCase):
    def setUp(self):
        SystemSetting.objects.create(key="collection.auto_dispatch_trucks", value="false", value_type="bool")
        self.zone = f.zone()
        self.point = f.collection_point(self.zone)
        self.main = f.main_bin(self.point)
        self.vehicle, self.driver = f.vehicle_with_driver(self.zone)
        self.facility = f.facility()
        self.admin = f.user(Role.ADMIN)

    def test_finished_trip_is_listed_as_completed(self):
        mbr = cs.ensure_main_bin_request(self.main, trigger=Trigger.MANUAL, requested_by=self.admin)
        cs.request_truck(mbr, self.admin)
        cs.assign_truck(mbr, self.vehicle, self.driver, self.admin)
        client = APIClient()
        client.force_authenticate(self.driver)
        d = client.get("/api/dashboard/summary/").json()
        self.assertEqual([a["code"] for a in d["assignments"]], [mbr.code])
        self.assertEqual(d["completed_assignments"], [])
        cs.driver_accept(mbr, self.driver)
        cs.driver_depart(mbr, self.driver)
        cs.confirm_pickup(mbr, self.driver, pickup_weight_kg="120")
        cs.confirm_delivery(mbr, self.driver, self.facility)
        d = client.get("/api/dashboard/summary/").json()
        self.assertEqual(d["assignments"], [])
        self.assertEqual([a["code"] for a in d["completed_assignments"]], [mbr.code])
        self.assertEqual(MainBinCollectionRequest.objects.get().status, "COMPLETED")
