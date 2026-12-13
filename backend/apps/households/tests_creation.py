"""Households are created by staff together with their sign-in account and bin(s); no self sign-up."""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.core import factories as f
from apps.households.models import Household, HouseholdMember


def client_for(user=None):
    c = APIClient()
    if user:
        c.force_authenticate(user)
    return c


class HouseholdCreationTests(TestCase):
    def setUp(self):
        self.zone = f.zone("Kimironko")
        self.other = f.zone("Remera")
        self.admin = f.user(Role.ADMIN)
        self.manager = f.user(Role.ZONE_MANAGER)
        f.assign(self.manager, self.zone, "ZONE_MANAGER")

    def body(self, **extra):
        return {"name": "Uwase family", "representative_name": "Aline Uwase", "contact_number": "+250788111222",
                "zone": self.zone.id, "account_username": "uwase", "account_password": "Strong#Pass99",
                "bin_perishable": True, "bin_non_perishable": False, **extra}

    def test_self_signup_is_closed(self):
        r = client_for().post("/api/auth/register/", {"username": "x", "password": "Strong#Pass99"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(User.objects.filter(username="x").exists())

    def test_zone_manager_creates_household_account_and_chosen_bin(self):
        r = client_for(self.manager).post("/api/households/", self.body(), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        hh = Household.objects.get(name="Uwase family")
        self.assertEqual(list(hh.bins.values_list("waste_type", flat=True)), ["PERISHABLE"])
        user = User.objects.get(username="uwase")
        self.assertEqual((user.role, user.must_change_password, user.first_name), (Role.HOUSEHOLD, True, "Aline"))
        self.assertTrue(user.check_password("Strong#Pass99"))
        self.assertTrue(HouseholdMember.objects.filter(household=hh, user=user, is_primary=True).exists())
        login = client_for().post("/api/auth/login/", {"username": "uwase", "password": "Strong#Pass99"}, format="json")
        self.assertEqual(login.status_code, 200)

    def test_a_bin_and_an_account_are_required(self):
        c = client_for(self.admin)
        r = c.post("/api/households/", self.body(bin_perishable=False), format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("bin_perishable", r.data)
        r = c.post("/api/households/", self.body(account_username=""), format="json")
        self.assertIn("account_username", r.data)
        r = c.post("/api/households/", self.body(account_password="123"), format="json")
        self.assertIn("account_password", r.data)
        f.user(Role.HOUSEHOLD, username="uwase")
        r = c.post("/api/households/", self.body(), format="json")
        self.assertIn("account_username", r.data)
        self.assertFalse(Household.objects.filter(name="Uwase family").exists())

    def test_zone_manager_only_in_own_zone_and_collector_cannot_create(self):
        r = client_for(self.manager).post("/api/households/", self.body(zone=self.other.id), format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("zone", r.data)
        r = client_for(f.user(Role.WASTE_COLLECTOR)).post("/api/households/", self.body(), format="json")
        self.assertEqual(r.status_code, 403)

    def test_details_can_be_filled_in_after_creation(self):
        c = client_for(self.manager)
        r = c.post("/api/households/", self.body(contact_number=""), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        hh_id = r.data["id"]
        self.assertEqual((r.data["has_account"], r.data["account_username_display"], r.data["bin_types"]), (True, "uwase", ["Perishable"]))
        r = c.patch(f"/api/households/{hh_id}/", {"contact_number": "+250788999000", "address_line": "KG 7 Ave",
                                                   "latitude": "-1.944100", "longitude": "30.127000"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Household.objects.get(pk=hh_id).contact_number, "+250788999000")

    def test_existing_household_gets_account_and_bin_later(self):
        hh = f.household(self.zone, with_user=False)
        c = client_for(self.manager)
        self.assertFalse(c.get(f"/api/households/{hh.id}/").data["has_account"])
        r = c.post(f"/api/households/{hh.id}/create-account/", {"username": "late", "password": "Strong#Pass99"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(HouseholdMember.objects.filter(household=hh, user__username="late", is_primary=True).exists())
        again = c.post(f"/api/households/{hh.id}/create-account/", {"username": "late2", "password": "Strong#Pass99"}, format="json")
        self.assertEqual(again.status_code, 400)
        r = c.post(f"/api/households/{hh.id}/provision-bins/", {"waste_type": "NON_PERISHABLE"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(list(hh.bins.values_list("waste_type", flat=True)), ["NON_PERISHABLE"])
        other = f.household(self.other, with_user=False)
        self.assertEqual(c.post(f"/api/households/{other.id}/provision-bins/", {"waste_type": "PERISHABLE"}, format="json").status_code, 404)

    def test_household_user_from_user_management_gets_chosen_bins(self):
        r = client_for(self.admin).post("/api/users/", {"username": "hh2", "password": "Strong#Pass99", "role": "HOUSEHOLD",
                                                        "zone": self.zone.id, "first_name": "Eric", "phone_number": "+250788000999",
                                                        "bin_perishable": False, "bin_non_perishable": True}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        hh = HouseholdMember.objects.get(user__username="hh2").household
        self.assertEqual(list(hh.bins.values_list("waste_type", flat=True)), ["NON_PERISHABLE"])
        r = client_for(self.admin).post("/api/users/", {"username": "hh3", "password": "Strong#Pass99", "role": "HOUSEHOLD",
                                                        "zone": self.zone.id, "bin_perishable": False, "bin_non_perishable": False},
                                        format="json")
        self.assertEqual(r.status_code, 400)


class PdfExportTests(TestCase):
    def setUp(self):
        self.zone = f.zone("Kimironko")
        self.admin = f.user(Role.ADMIN)
        f.household_with_bins(self.zone)

    def test_every_management_table_downloads_as_pdf(self):
        from apps.dashboard.resources import resources_for

        self.client.force_login(self.admin)
        for slug in ("users", "payments", "iot-devices", "sensor-readings", "households", "monthly-bills"):
            if slug not in resources_for(self.admin):
                continue
            r = self.client.get(f"/manage/{slug}/pdf/?search=")
            self.assertEqual(r.status_code, 200, slug)
            self.assertEqual(r["Content-Type"], "application/pdf", slug)
            self.assertTrue(r.content.startswith(b"%PDF"), slug)
        for slug in resources_for(self.admin):  # all of them work, not just the ones above
            self.assertEqual(self.client.get(f"/manage/{slug}/pdf/").status_code, 200, slug)

    def test_pdf_respects_roles(self):
        self.client.force_login(f.user(Role.WASTE_COLLECTOR))
        self.assertEqual(self.client.get("/manage/users/pdf/").status_code, 403)
