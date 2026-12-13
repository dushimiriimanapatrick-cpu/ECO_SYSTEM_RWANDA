"""API tests: authentication, RBAC isolation and the full end-to-end workflow (prompt §31)."""
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.collections.models import CollectionRequest, MainBinCollectionRequest
from apps.core import factories as f
from apps.notifications.models import Notification

PW = f.DEFAULT_PASSWORD


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class AuthApiTests(TestCase):
    def test_register_login_profile_refresh_logout(self):
        c = APIClient()
        # households cannot sign up themselves: their account is created with their bin by staff
        r = c.post("/api/auth/register/", {"username": "newhh", "password": "Strong#Pass99", "email": "n@example.com"}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(User.objects.filter(username="newhh").exists())
        User.objects.create_user(username="newhh", password="Strong#Pass99", email="n@example.com", role=Role.HOUSEHOLD)
        r = c.post("/api/auth/login/", {"username": "newhh", "password": "Strong#Pass99"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["user"]["role"], "HOUSEHOLD")
        access, refresh = r.data["access"], r.data["refresh"]
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(c.get("/api/auth/profile/").data["username"], "newhh")
        # a self-registered household sees no data until linked by an admin
        self.assertEqual(c.get("/api/bins/").data["count"], 0)
        rotated = APIClient().post("/api/auth/refresh/", {"refresh": refresh}, format="json")
        self.assertEqual(rotated.status_code, 200)
        # rotation blacklists the old refresh token
        self.assertEqual(APIClient().post("/api/auth/refresh/", {"refresh": refresh}, format="json").status_code, 401)
        r = c.post("/api/auth/logout/", {"refresh": rotated.data["refresh"]}, format="json")
        self.assertEqual(r.status_code, 205)
        self.assertEqual(APIClient().post("/api/auth/refresh/", {"refresh": rotated.data["refresh"]}, format="json").status_code, 401)

    def test_wrong_password_rejected_and_audited(self):
        f.user(Role.ADMIN, username="adm")
        r = APIClient().post("/api/auth/login/", {"username": "adm", "password": "nope"}, format="json")
        self.assertEqual(r.status_code, 401)
        from apps.audit.models import AuditLog

        self.assertTrue(AuditLog.objects.filter(action="auth.login_failed", actor_label="adm").exists())

    def test_unauthenticated_access_denied(self):
        self.assertEqual(APIClient().get("/api/households/").status_code, 401)


class RbacTests(TestCase):
    def setUp(self):
        self.zone_a, self.zone_b = f.zone("A"), f.zone("B")
        self.hh_a, self.bin_a, _ = f.household_with_bins(self.zone_a)
        self.hh_b, self.bin_b, _ = f.household_with_bins(self.zone_b)
        self.user_a = self.hh_a.primary_user
        self.manager_a = f.user(Role.ZONE_MANAGER)
        f.assign(self.manager_a, self.zone_a, "ZONE_MANAGER")
        self.collector_a = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.collector_a, self.zone_a, "WASTE_COLLECTOR")
        self.staff = f.user(Role.PLATFORM_STAFF)
        self.admin = f.user(Role.ADMIN)
        self.superadmin = f.user(Role.SUPER_ADMIN)

    def test_household_isolation(self):
        c = client_for(self.user_a)
        ids = [h["id"] for h in c.get("/api/households/").data["results"]]
        self.assertEqual(ids, [self.hh_a.id])
        self.assertEqual(c.get(f"/api/households/{self.hh_b.id}/").status_code, 404)
        self.assertEqual(c.get(f"/api/bins/{self.bin_b.id}/").status_code, 404)
        self.assertEqual(c.get(f"/api/bins/{self.bin_b.id}/readings/").status_code, 404)
        self.assertEqual(c.post("/api/zones/", {"name": "Hack"}, format="json").status_code, 403)

    def test_zone_manager_limited_to_zone(self):
        c = client_for(self.manager_a)
        self.assertEqual({h["id"] for h in c.get("/api/households/").data["results"]}, {self.hh_a.id})
        self.assertEqual(c.get(f"/api/zones/{self.zone_b.id}/").status_code, 404)

    def test_collector_sees_only_assigned_tasks(self):
        from apps.collections.services import ensure_collection_request

        req_a = ensure_collection_request(self.bin_a)  # auto-assigned to collector_a
        ensure_collection_request(self.bin_b)  # zone B, no collector
        c = client_for(self.collector_a)
        codes = [r["code"] for r in c.get("/api/collections/requests/").data["results"]]
        self.assertEqual(codes, [req_a.code])
        # collectors may not assign or cancel
        self.assertEqual(c.post(f"/api/collections/requests/{req_a.id}/cancel/", {"reason": "x"}, format="json").status_code, 403)

    def test_admin_cannot_create_admins_but_superadmin_can(self):
        payload = {"username": "newadmin", "password": "Strong#Pass99", "role": "ADMIN"}
        self.assertEqual(client_for(self.admin).post("/api/users/", payload, format="json").status_code, 400)
        self.assertEqual(client_for(self.superadmin).post("/api/users/", payload, format="json").status_code, 201)

    def test_staff_monitors_but_cannot_register(self):
        c = client_for(self.staff)
        self.assertEqual(c.get("/api/households/").data["count"], 2)
        self.assertEqual(c.post("/api/zones/", {"name": "Z"}, format="json").status_code, 403)
        self.assertEqual(c.get("/api/settings/").status_code, 403)

    def test_settings_permissions(self):
        from apps.core.models import ensure_default_settings, SystemSetting

        ensure_default_settings()
        threshold = SystemSetting.objects.get(key="bin.threshold.full")
        iot = SystemSetting.objects.get(key="iot.offline_after_seconds")
        admin = client_for(self.admin)
        self.assertEqual(admin.patch(f"/api/settings/{threshold.id}/", {"value": "90"}, format="json").status_code, 200)
        self.assertEqual(admin.patch(f"/api/settings/{threshold.id}/", {"value": "10"}, format="json").status_code, 400)  # below almost_full
        self.assertEqual(admin.patch(f"/api/settings/{iot.id}/", {"value": "600"}, format="json").status_code, 403)
        self.assertEqual(client_for(self.superadmin).patch(f"/api/settings/{iot.id}/", {"value": "600"}, format="json").status_code, 200)

    def test_reports_scoped_and_exportable(self):
        c = client_for(self.manager_a)
        r = c.get("/api/reports/zones/")
        self.assertEqual([z["id"] for z in r.data["zones"]], [self.zone_a.id])
        self.assertEqual(c.get("/api/reports/waste/?export=csv")["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(client_for(self.admin).get("/api/reports/collections/?export=pdf")["Content-Type"], "application/pdf")
        self.assertEqual(client_for(self.user_a).get("/api/reports/waste/").status_code, 403)


class EndToEndWorkflowTests(TestCase):
    """Prompt §31 steps 1-26 executed only through the public APIs."""

    def test_full_workflow(self):
        from apps.core.models import SystemSetting

        # walks through the manual dispatcher steps (automatic dispatch: apps/collections/tests_automation.py)
        SystemSetting.objects.create(key="collection.auto_dispatch_trucks", value="false", value_type="bool")
        admin = f.user(Role.ADMIN)
        api = client_for(admin)
        village = f.village()

        # 1-2. zone + household (bins auto-provisioned = step 4)
        zone = api.post("/api/zones/", {"name": "Kimironko Zone 1", "district": village.cell.sector.district_id}, format="json").data
        hh_user = f.user(Role.HOUSEHOLD)
        hh = api.post("/api/households/", {
            "name": "Mukamana family", "contact_number": "+250788000111", "zone": zone["id"], "village": village.id,
            "latitude": "-1.944100", "longitude": "30.127000", "primary_user": hh_user.id,
            "bin_perishable": True, "bin_non_perishable": True,
        }, format="json")
        self.assertEqual(hh.status_code, 201, hh.content)
        hh = hh.data
        bins = api.get(f"/api/households/{hh['id']}/bins/").data
        self.assertEqual(sorted(b["waste_type"] for b in bins), ["NON_PERISHABLE", "PERISHABLE"])
        perishable = next(b for b in bins if b["waste_type"] == "PERISHABLE")

        # staff: collector, main-bin manager, main bin, truck, driver, facility
        collector = f.user(Role.WASTE_COLLECTOR)
        bin_manager = f.user(Role.MAIN_BIN_MANAGER)
        for u, role in ((collector, "WASTE_COLLECTOR"), (bin_manager, "MAIN_BIN_MANAGER")):
            self.assertEqual(api.post("/api/zone-assignments/", {"zone": zone["id"], "user": u.id, "assignment_role": role}, format="json").status_code, 201)
        point = api.post("/api/collection-points/", {"name": "Bibare collection point", "zone": zone["id"], "manager": bin_manager.id,
                                                      "latitude": "-1.950000", "longitude": "30.130000"}, format="json").data
        main_bin = api.post("/api/bins/", {"category": "MAIN", "waste_type": "PERISHABLE", "collection_point": point["id"],
                                           "max_weight_kg": "200", "height_cm": "150"}, format="json")
        self.assertEqual(main_bin.status_code, 201, main_bin.content)
        main_bin = main_bin.data
        vehicle = api.post("/api/vehicles/", {"registration_number": "RAD 123 B", "capacity_kg": "3000"}, format="json").data
        driver = f.user(Role.DRIVER)
        api.post("/api/drivers/", {"user": driver.id, "license_number": "RW-DL-1"}, format="json")
        self.assertEqual(api.post("/api/vehicle-assignments/", {"vehicle": vehicle["id"], "driver": driver.id}, format="json").status_code, 201)
        facility = api.post("/api/facilities/", {"name": "Nduba transfer station", "facility_type": "TRANSFER_STATION"}, format="json").data

        # 5. IoT devices
        dev = api.post("/api/iot/devices/", {"device_id": "ESP32-001", "name": "HH perishable node", "bin": perishable["id"]}, format="json")
        self.assertEqual(dev.status_code, 201, dev.content)
        main_dev = api.post("/api/iot/devices/", {"device_id": "ESP32-100", "name": "Main bin node", "bin": main_bin["id"],
                                                  "device_type": "MAIN_BIN_NODE"}, format="json").data
        key = api.post(f"/api/iot/devices/{dev.data['id']}/rotate-key/").data["api_key"]
        main_key = api.post(f"/api/iot/devices/{main_dev['id']}/rotate-key/").data["api_key"]

        def send(device_id, api_key, **payload):
            body = {"device_id": device_id, "timestamp": timezone.now().isoformat(), **payload}
            return APIClient().post("/api/iot/ingest/", body, format="json", HTTP_X_DEVICE_ID=device_id, HTTP_X_DEVICE_KEY=api_key)

        # bad key is refused
        self.assertEqual(send("ESP32-001", "wrong", distance_cm=30).status_code, 401)
        # 6-9. readings stored & visible to household
        self.assertEqual(send("ESP32-001", key, distance_cm=30, weight_kg=9, message_id="1").status_code, 201)
        household_api = client_for(hh_user)
        summary = household_api.get("/api/dashboard/summary/").data
        hb = next(b for b in summary["bins"] if b["id"] == perishable["id"])
        self.assertEqual((hb["fill_level_percent"], hb["status"]), ("50.00", "FILLING"))

        # 10-12. full -> request -> collector notified
        r = send("ESP32-001", key, distance_cm=2, weight_kg=19.5, message_id="2")
        self.assertEqual(r.data["collection_request"][:3], "CR-")
        req = CollectionRequest.objects.get()
        self.assertEqual(req.assigned_collector, collector)
        self.assertTrue(Notification.objects.filter(recipient=collector, related_collection_request=req).exists())

        # 13-16. collector accepts, goes, confirms (offline replay safe), transfers
        col = client_for(collector)
        self.assertEqual(col.post(f"/api/collections/requests/{req.id}/accept/").data["status"], "ACCEPTED")
        self.assertEqual(col.post(f"/api/collections/requests/{req.id}/start/").data["status"], "ON_THE_WAY")
        body = {"weight_kg": "19.00", "client_event_id": "offline-123", "qr_code": perishable["code"], "collected_at": "2026-11-18T08:00:00Z"}
        self.assertEqual(col.post(f"/api/collections/requests/{req.id}/collect/", body, format="json").data["status"], "COLLECTED")
        self.assertEqual(col.post(f"/api/collections/requests/{req.id}/collect/", body, format="json").status_code, 200)  # replay
        t = col.post("/api/transfers/", {"collection_request": req.id, "destination_main_bin": main_bin["id"], "client_event_id": "tr-1"}, format="json")
        self.assertEqual(t.status_code, 201, t.content)

        # 17. main bin ledger records incoming transfer
        mb = api.get(f"/api/main-bins/{main_bin['id']}/").data
        self.assertEqual(mb["ledger_weight_kg"], "19.00")
        self.assertEqual(api.get(f"/api/main-bins/{main_bin['id']}/transfers/").data["count"], 1)

        # verification reading of household bin closes the request
        send("ESP32-001", key, distance_cm=59, weight_kg=0.2, message_id="3")
        req.refresh_from_db()
        self.assertEqual(req.status, "COMPLETED")

        # 18-19. main bin sensor -> full -> manager alerted
        send("ESP32-100", main_key, distance_cm=5, weight_kg=190, message_id="m1")
        mbr = MainBinCollectionRequest.objects.get()
        self.assertTrue(Notification.objects.filter(recipient=bin_manager, related_main_bin_request=mbr).exists())

        # 20. manager requests truck ; 21. admin assigns driver ; 22. driver notified
        mgr = client_for(bin_manager)
        self.assertEqual(mgr.post(f"/api/collections/main-bin-requests/{mbr.id}/request-truck/").data["status"], "TRUCK_REQUESTED")
        a = api.post(f"/api/collections/main-bin-requests/{mbr.id}/assign/", {"vehicle": vehicle["id"], "driver": driver.id}, format="json")
        self.assertEqual(a.data["status"], "ASSIGNED", a.content)
        self.assertTrue(Notification.objects.filter(recipient=driver, title="New truck assignment").exists())

        # 23-25. driver accepts, departs, picks up, delivers
        drv = client_for(driver)
        self.assertEqual(len(drv.get("/api/dashboard/summary/").data["assignments"]), 1)
        for step in ("accept", "depart"):
            self.assertEqual(drv.post(f"/api/collections/main-bin-requests/{mbr.id}/{step}/").status_code, 200)
        self.assertEqual(drv.post(f"/api/collections/main-bin-requests/{mbr.id}/pickup/", {"pickup_weight_kg": "188"}, format="json").data["status"], "PICKED_UP")
        d = drv.post(f"/api/collections/main-bin-requests/{mbr.id}/deliver/", {"destination": facility["id"]}, format="json")
        self.assertEqual(d.data["status"], "COMPLETED")

        # 26. admin sees everything in reports (no double counting)
        waste = api.get("/api/reports/waste/").data["summary"]
        self.assertEqual(Decimal(waste["total_collected_kg"]), Decimal("19.00"))
        self.assertEqual(Decimal(waste["transferred_to_main_bins_kg"]), Decimal("19.00"))
        self.assertEqual(Decimal(waste["transported_by_trucks_kg"]), Decimal("188.00"))
        self.assertEqual(api.get("/api/audit-logs/").status_code, 200)
        kpis = api.get("/api/dashboard/summary/").data["kpis"]
        self.assertEqual(kpis["households"], 1)
        self.assertEqual(kpis["completed_collections"], 1)


class DevCorsTests(TestCase):
    """Flutter web (flutter run -d chrome) calls the API from another local origin in development."""

    def test_preflight_and_response_headers_for_local_origin(self):
        from django.test import override_settings

        with override_settings(DEBUG=True):
            pre = self.client.options("/api/auth/login/", HTTP_ORIGIN="http://localhost:52095",
                                      HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST", HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type")
            self.assertEqual(pre.status_code, 204)
            self.assertEqual(pre["Access-Control-Allow-Origin"], "http://localhost:52095")
            self.assertIn("Authorization", pre["Access-Control-Allow-Headers"])
            r = self.client.get("/api/health/", HTTP_ORIGIN="http://127.0.0.1:52095")
            self.assertEqual(r["Access-Control-Allow-Origin"], "http://127.0.0.1:52095")
            self.assertNotIn("Access-Control-Allow-Origin", self.client.get("/api/health/", HTTP_ORIGIN="https://evil.example").headers)
        with override_settings(DEBUG=False):
            r = self.client.get("/api/health/", HTTP_ORIGIN="http://localhost:52095", secure=True)
            self.assertNotIn("Access-Control-Allow-Origin", r.headers)
