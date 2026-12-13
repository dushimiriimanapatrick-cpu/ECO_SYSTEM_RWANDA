"""Self-registration in the app → admin approval → household, bins and collector without manual linking."""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.bins.models import Bin
from apps.core import factories as f
from apps.households.models import Household, HouseholdMember, HouseholdRegistration
from apps.notifications.models import Notification
from apps.zones.geo import contains, zone_for

R = HouseholdRegistration.Status
SQUARE = {"type": "Polygon", "coordinates": [[[30.10, -1.96], [30.14, -1.96], [30.14, -1.93], [30.10, -1.93], [30.10, -1.96]]]}


class _Result:
    def __init__(self, status_code, data):
        self.status_code, self.data, self.content = status_code, data, str(data).encode()


def legacy_signup(body):
    """What the (now closed) app sign-up endpoint did, so older pending registrations stay testable."""
    from apps.accounts.serializers import RegisterSerializer
    from apps.households.registration import auto_approve
    from apps.notifications import services as notify

    s = RegisterSerializer(data=body)
    if not s.is_valid():
        return _Result(400, s.errors)
    s.save()
    reg = s.registration
    hh = auto_approve(reg)
    if hh is None:
        notify.household_registration_submitted(reg)
    return _Result(201, {"registration_status": "APPROVED" if hh else "PENDING"})


def client_for(user=None):
    c = APIClient()
    if user:
        c.force_authenticate(user)
    return c


class RegistrationFlowTests(TestCase):
    """Manual-approval mode (setting households.auto_approve_registrations = false)."""

    def setUp(self):
        from apps.core.models import SystemSetting

        SystemSetting.objects.create(key="households.auto_approve_registrations", value="false", value_type="bool")
        self.zone = f.zone("Kimironko", boundary_geojson=SQUARE)
        self.other = f.zone("Elsewhere")
        f.zone("Closed", status="INACTIVE")
        self.admin = f.user(Role.ADMIN)
        self.manager = f.user(Role.ZONE_MANAGER)
        f.assign(self.manager, self.zone, "ZONE_MANAGER")
        self.collector = f.user(Role.WASTE_COLLECTOR)
        f.assign(self.collector, self.zone, "WASTE_COLLECTOR")

    def register(self, expect=201, **extra):
        body = {"username": "newhome", "password": "Strong#Pass99", "first_name": "Aline", "last_name": "Uwase",
                "phone_number": "+250788111222", "email": "aline@example.com", **extra}
        r = legacy_signup(body)
        self.assertEqual(r.status_code, expect, r.content)
        return r

    # ---- signing up -----------------------------------------------------------------
    def test_signup_with_home_details_creates_pending_registration_and_alerts_staff(self):
        r = self.register(household_name="Uwase family", address_line="KG 11 Ave, house 5", latitude="-1.9450", longitude="30.1200")
        self.assertEqual(r.data["registration_status"], "PENDING")
        reg = HouseholdRegistration.objects.get(user__username="newhome")
        self.assertEqual((reg.status, reg.household_name, reg.contact_number), (R.PENDING, "Uwase family", "+250788111222"))
        self.assertEqual(reg.zone, self.zone)  # found from the GPS point inside the zone boundary
        for u in (self.admin, self.manager):
            self.assertTrue(Notification.objects.filter(recipient=u, title="New household registration").exists())
        self.assertFalse(Notification.objects.filter(recipient=self.collector, title="New household registration").exists())

    def test_old_app_without_home_details_still_registers(self):
        self.register()
        reg = HouseholdRegistration.objects.get(user__username="newhome")
        self.assertEqual((reg.household_name, reg.representative_name, reg.zone), ("Uwase household", "Aline Uwase", None))
        self.assertTrue(Notification.objects.filter(recipient=self.admin, title="New household registration").exists())

    def test_signup_validation_creates_nothing(self):
        self.register(expect=400, latitude="-1.9", longitude="35.0")  # outside Rwanda
        self.register(expect=400, latitude="-1.9")  # half a location
        self.register(expect=400, zone=HouseholdRegistration._meta.get_field("zone").related_model.objects.get(name="Closed").id)
        self.assertFalse(User.objects.filter(username="newhome").exists())

    def test_public_zone_options(self):
        r = client_for().get("/api/auth/register/options/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual({z["name"] for z in r.data["zones"]}, {"Kimironko", "Elsewhere"})

    # ---- the household's own view ------------------------------------------------------
    def test_household_sees_and_corrects_its_registration(self):
        self.register(zone=self.other.id)
        user = User.objects.get(username="newhome")
        c = client_for(user)
        self.assertEqual(c.get("/api/auth/registration/").data["registration"]["status"], "PENDING")
        self.assertEqual(c.get("/api/dashboard/summary/").data["registration"]["zone_name"], "Elsewhere")
        r = c.patch("/api/auth/registration/", {"zone": self.zone.id, "address_line": "Near the market"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data["registration"]["zone_name"], r.data["registration"]["address_line"]), ("Kimironko", "Near the market"))
        self.assertEqual(client_for(self.collector).get("/api/auth/registration/").status_code, 403)

    # ---- approval ----------------------------------------------------------------------
    def test_approve_creates_household_bins_and_link_and_notifies(self):
        self.register(household_name="Uwase family", latitude="-1.9450", longitude="30.1200", address_line="KG 11 Ave")
        reg = HouseholdRegistration.objects.get()
        r = client_for(self.admin).post(f"/api/household-registrations/{reg.id}/approve/", {"collector": self.collector.id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        reg.refresh_from_db()
        hh = reg.household
        self.assertEqual((reg.status, hh.name, hh.zone, hh.address_line), (R.APPROVED, "Uwase family", self.zone, "KG 11 Ave"))
        self.assertTrue(HouseholdMember.objects.filter(household=hh, user=reg.user, is_primary=True).exists())
        bins = Bin.objects.filter(household=hh, is_active=True)
        self.assertEqual(sorted(bins.values_list("waste_type", flat=True)), ["NON_PERISHABLE", "PERISHABLE"])
        self.assertTrue(all(b.assigned_collector == self.collector for b in bins))
        note = Notification.objects.get(recipient=reg.user, title="Your household is registered")
        self.assertIn(hh.code, note.message)
        summary = client_for(reg.user).get("/api/dashboard/summary/").data
        self.assertEqual((summary["household"]["code"], len(summary["bins"])), (hh.code, 2))
        self.assertEqual(summary["registration"]["status"], "APPROVED")
        again = client_for(self.admin).post(f"/api/household-registrations/{reg.id}/approve/", {}, format="json")
        self.assertEqual(again.status_code, 400)

    def test_approve_needs_a_zone_and_admin_role(self):
        self.register()
        reg = HouseholdRegistration.objects.get()
        self.assertEqual(client_for(self.admin).post(f"/api/household-registrations/{reg.id}/approve/", {}, format="json").status_code, 400)
        reg.zone = self.zone
        reg.save()
        self.assertEqual(client_for(self.manager).post(f"/api/household-registrations/{reg.id}/approve/", {}, format="json").status_code, 403)
        r = client_for(self.admin).patch(f"/api/household-registrations/{reg.id}/approve/",
                                         {"zone": self.other.id, "household_name": "Renamed", "bin_perishable": False}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        hh = Household.objects.get(name="Renamed")
        self.assertEqual((hh.zone, list(hh.bins.values_list("waste_type", flat=True))), (self.other, ["NON_PERISHABLE"]))

    def test_reject_then_resubmit(self):
        self.register(zone=self.zone.id)
        reg = HouseholdRegistration.objects.get()
        admin = client_for(self.admin)
        self.assertEqual(admin.post(f"/api/household-registrations/{reg.id}/reject/", {}, format="json").status_code, 400)
        r = admin.post(f"/api/household-registrations/{reg.id}/reject/", {"reason": "Address missing"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(Notification.objects.filter(recipient=reg.user, title="Household registration needs changes",
                                                    message__contains="Address missing").exists())
        before = Notification.objects.filter(recipient=self.admin, title="New household registration").count()
        r = client_for(reg.user).patch("/api/auth/registration/", {"address_line": "KG 5 St, house 9"}, format="json")
        self.assertEqual(r.data["registration"]["status"], "PENDING")
        self.assertEqual(r.data["registration"]["rejection_reason"], "")
        self.assertEqual(Notification.objects.filter(recipient=self.admin, title="New household registration").count(), before + 1)

    def test_zone_manager_sees_only_their_zone(self):
        self.register(zone=self.zone.id)
        User.objects.create_user(username="far", password="x", role=Role.HOUSEHOLD)
        from apps.households.registration import submit

        submit(User.objects.get(username="far"), {"zone": self.other})
        self.assertEqual(client_for(self.admin).get("/api/household-registrations/").data["count"], 2)
        self.assertEqual(client_for(self.manager).get("/api/household-registrations/").data["count"], 1)
        self.assertEqual(client_for(self.collector).get("/api/household-registrations/").status_code, 403)

    def test_linking_by_hand_closes_the_registration(self):
        self.register()
        user = User.objects.get(username="newhome")
        r = client_for(self.admin).post("/api/households/", {"name": "Hand made", "contact_number": "0788", "zone": self.zone.id,
                                                             "primary_user": user.id, "bin_perishable": True}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        reg = HouseholdRegistration.objects.get(user=user)
        self.assertEqual((reg.status, reg.household.name), (R.APPROVED, "Hand made"))
        r = client_for(user).patch("/api/auth/registration/", {"address_line": "x"}, format="json")
        self.assertEqual(r.status_code, 400)  # already linked

    def test_dashboard_pages(self):
        self.register()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/"), "1 household registration waiting for approval")
        self.assertEqual(self.client.get("/manage/household-registrations/").status_code, 200)


class ZoneGeoTests(TestCase):
    def test_point_in_polygon_and_lookup(self):
        self.assertTrue(contains(SQUARE, -1.945, 30.12))
        self.assertFalse(contains(SQUARE, -1.90, 30.12))
        self.assertTrue(contains({"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [SQUARE["coordinates"]]}}, -1.945, 30.12))
        self.assertFalse(contains({"type": "Polygon", "coordinates": "bad"}, -1.945, 30.12))
        z = f.zone("Geo", boundary_geojson=SQUARE)
        self.assertEqual(zone_for(-1.945, 30.12), z)
        self.assertIsNone(zone_for(-2.5, 29.5))
        village = f.village()
        z.sectors.add(village.cell.sector)
        self.assertEqual(zone_for(village=village), z)


class ImmediateBinsTests(TestCase):
    """Default mode: a new household account gets its household and both bins at once."""

    def setUp(self):
        self.zone = f.zone("Kimironko", boundary_geojson=SQUARE)
        self.admin = f.user(Role.ADMIN)
        self.manager = f.user(Role.ZONE_MANAGER)
        f.assign(self.manager, self.zone, "ZONE_MANAGER")

    def test_app_signup_gets_bins_immediately(self):
        body = {"username": "fasthome", "password": "Strong#Pass99", "first_name": "Eric", "last_name": "Mugisha",
                "phone_number": "+250788000111", "zone": self.zone.pk, "address_line": "KG 5 Ave"}
        r = legacy_signup(body)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["registration_status"], "APPROVED")
        user = User.objects.get(username="fasthome")
        hh = HouseholdMember.objects.get(user=user, is_primary=True).household
        self.assertEqual(sorted(hh.bins.values_list("waste_type", flat=True)), ["NON_PERISHABLE", "PERISHABLE"])
        self.assertEqual(HouseholdRegistration.objects.get(user=user).status, R.APPROVED)
        self.assertTrue(Notification.objects.filter(recipient=self.manager, title="New household registered").exists())
        self.assertEqual(len(client_for(user).get("/api/dashboard/summary/").data["bins"]), 2)

    def test_signup_without_known_zone_waits_for_staff(self):
        r = legacy_signup({"username": "nozone", "password": "Strong#Pass99", "first_name": "A",
                           "last_name": "B", "phone_number": "+250788000222"})
        self.assertEqual(r.data["registration_status"], "PENDING")
        self.assertFalse(Bin.objects.exists())

    def test_admin_created_household_account_gets_bins(self):
        c = client_for(self.admin)
        r = c.post("/api/users/", {"username": "hh_admin", "password": "Strong#Pass99", "role": "HOUSEHOLD",
                                   "first_name": "Grace", "last_name": "Ingabire", "phone_number": "+250788000333"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("zone", r.data)
        r = c.post("/api/users/", {"username": "hh_admin", "password": "Strong#Pass99", "role": "HOUSEHOLD", "zone": self.zone.pk,
                                   "first_name": "Grace", "last_name": "Ingabire", "phone_number": "+250788000333"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        hh = HouseholdMember.objects.get(user__username="hh_admin").household
        self.assertEqual(hh.zone, self.zone)
        self.assertEqual(hh.bins.filter(is_active=True).count(), 2)
