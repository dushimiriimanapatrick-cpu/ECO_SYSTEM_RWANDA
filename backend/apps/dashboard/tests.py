"""Smoke tests: every dashboard page renders for allowed roles and is refused for others."""
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Role
from apps.core import factories as f
from apps.dashboard.resources import build_resources


class DashboardPagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.zone = f.zone()
        cls.hh, cls.bin, _ = f.household_with_bins(cls.zone)
        f.device(cls.bin)
        cls.users = {role: f.user(role) for role in Role}
        f.assign(cls.users[Role.ZONE_MANAGER], cls.zone, "ZONE_MANAGER")

    def test_login_page_and_redirect(self):
        self.assertEqual(self.client.get(reverse("dashboard:login")).status_code, 200)
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 302)

    def test_every_page_for_every_role(self):
        pages = ["dashboard:home", "dashboard:iot", "dashboard:map", "dashboard:analytics", "dashboard:reports", "dashboard:profile", "dashboard:password_change"]
        for role, user in self.users.items():
            self.client.force_login(user)
            for name in pages:
                r = self.client.get(reverse(name))
                self.assertIn(r.status_code, (200, 403), f"{role} {name}")
            for slug, cfg in build_resources().items():
                r = self.client.get(reverse("dashboard:resource", args=[slug]))
                expected = 200 if role in cfg["view_roles"] else 403
                self.assertEqual(r.status_code, expected, f"{role} {slug}")

    def test_admin_sees_bin_detail_household_cannot_see_other(self):
        self.client.force_login(self.users[Role.ADMIN])
        self.assertEqual(self.client.get(reverse("dashboard:bin_detail", args=[self.bin.id])).status_code, 200)
        self.client.force_login(self.users[Role.HOUSEHOLD])  # not linked to this household
        self.assertEqual(self.client.get(reverse("dashboard:bin_detail", args=[self.bin.id])).status_code, 404)
        self.client.force_login(self.hh.primary_user)
        self.assertEqual(self.client.get(reverse("dashboard:bin_detail", args=[self.bin.id])).status_code, 200)

    def test_household_cannot_open_analytics(self):
        self.client.force_login(self.hh.primary_user)
        self.assertEqual(self.client.get(reverse("dashboard:analytics")).status_code, 403)


class MapHouseholdFeaturesTests(TestCase):
    """The Rwanda map shows households (with bins, open request, collector) to the roles allowed to see them."""

    @classmethod
    def setUpTestData(cls):
        from rest_framework.test import APIClient  # noqa: F401  (used in tests)

        cls.zone_a, cls.zone_b = f.zone("Map A"), f.zone("Map B")
        cls.hh_a, cls.bin_a, _ = f.household_with_bins(cls.zone_a)
        cls.hh_b, _, _ = f.household_with_bins(cls.zone_b)
        cls.no_gps = f.household(cls.zone_a, latitude=None, longitude=None)
        cls.admin = f.user(Role.ADMIN)
        cls.manager = f.user(Role.ZONE_MANAGER)
        f.assign(cls.manager, cls.zone_a, "ZONE_MANAGER")
        cls.collector = f.user(Role.WASTE_COLLECTOR)
        cls.bin_a.assigned_collector = cls.collector
        cls.bin_a.save()
        cls.driver = f.user(Role.DRIVER)

    def features(self, user, **params):
        from rest_framework.test import APIClient

        c = APIClient()
        c.force_authenticate(user)
        r = c.get("/api/map/features/", params)
        self.assertEqual(r.status_code, 200)
        return r.data

    def homes(self, data):
        return {f["id"]: f for f in data["features"] if f["type"] == "household"}

    def test_admin_sees_every_located_household_with_details(self):
        d = self.features(self.admin)
        homes = self.homes(d)
        self.assertEqual(set(homes), {self.hh_a.id, self.hh_b.id})
        self.assertEqual(d["summary"], {"households": 3, "households_without_location": 1})
        h = homes[self.hh_a.id]
        self.assertEqual(len(h["bins"]), 2)
        self.assertEqual(next(b for b in h["bins"] if b["id"] == self.bin_a.id)["collector"], self.collector.display_name)
        self.assertIsNotNone(h["phone"])
        self.assertIn(h["color"], {"green", "orange", "red", "gray"})

    def test_scoping_per_role(self):
        self.assertEqual(set(self.homes(self.features(self.manager))), {self.hh_a.id})
        self.assertEqual(set(self.homes(self.features(self.collector))), {self.hh_a.id})  # responsible for one of its bins
        self.assertEqual(self.homes(self.features(self.driver)), {})
        member = self.hh_b.members.first().user
        self.assertEqual(set(self.homes(self.features(member))), {self.hh_b.id})

    def test_filters(self):
        self.assertEqual(set(self.homes(self.features(self.admin, zone=self.zone_b.id))), {self.hh_b.id})
        self.assertEqual(self.homes(self.features(self.admin, status="FULL")), {})
        self.assertEqual(self.homes(self.features(self.admin, collection_status="ASSIGNED")), {})

    def test_map_page_ships_rwanda_boundaries(self):
        import json

        from django.contrib.staticfiles import finders

        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard:map")), "geo/rwanda_boundaries.json")
        data = json.load(open(finders.find("geo/rwanda_boundaries.json"), encoding="utf-8"))
        self.assertEqual(len(data["country"]["features"]), 1)
        self.assertEqual(len(data["provinces"]["features"]), 5)
        self.assertEqual(len(data["districts"]["features"]), 30)
