"""Billing rules: zone-based fees, month-end reminder, overdue alert after the grace period, payments, RBAC."""
from datetime import date
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Role
from apps.core import factories as f
from apps.notifications.models import Notification

from . import services
from .models import AlertLevel, MonthlyBill, Payment


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class BillingRulesTests(TestCase):
    def setUp(self):
        self.zone_a = f.zone(monthly_fee=Decimal("3000"))
        self.zone_b = f.zone()  # no own fee -> platform default (2000)
        self.hh_a = f.household(self.zone_a)
        self.hh_b = f.household(self.zone_b)
        self.user_a = self.hh_a.primary_user

    def test_fee_depends_on_zone(self):
        bill_a, created = services.issue_bill(self.hh_a, date(2026, 11, 3))
        bill_b, _ = services.issue_bill(self.hh_b, date(2026, 11, 3))
        self.assertTrue(created)
        self.assertEqual(bill_a.amount, Decimal("3000"))
        self.assertEqual(bill_b.amount, Decimal("2000"))
        self.assertEqual(bill_a.period, date(2026, 11, 1))
        self.assertEqual(bill_a.due_date, date(2026, 11, 30))
        self.assertEqual(bill_a.grace_until, date(2026, 12, 5))
        # one bill per household per month
        self.assertFalse(services.issue_bill(self.hh_a, date(2026, 11, 20))[1])

    def test_free_zone_gets_no_bill(self):
        free = f.household(f.zone(monthly_fee=Decimal("0")))
        self.assertEqual(services.issue_bill(free, date(2026, 11, 1)), (None, False))

    def test_reminder_after_month_end_then_overdue_after_grace(self):
        bill, _ = services.issue_bill(self.hh_a, date(2026, 11, 1))
        self.assertEqual(bill.alert_level(date(2026, 11, 30)), AlertLevel.DUE)

        services.run_billing(date(2026, 12, 1))  # month ended unpaid
        bill.refresh_from_db()
        self.assertEqual(bill.status, MonthlyBill.Status.UNPAID)
        self.assertIsNotNone(bill.reminder_sent_at)
        notes = Notification.objects.filter(recipient=self.user_a, category="BILLING")
        self.assertEqual(notes.count(), 1)
        self.assertEqual(notes.first().severity, "WARNING")
        self.assertEqual(services.household_summary(self.hh_a, date(2026, 12, 1))["alert"], AlertLevel.REMINDER)

        services.run_billing(date(2026, 12, 3))  # no duplicate reminder
        self.assertEqual(notes.count(), 1)

        services.run_billing(date(2026, 12, 6))  # grace period (5 days) over
        bill.refresh_from_db()
        self.assertEqual(bill.status, MonthlyBill.Status.OVERDUE)
        self.assertTrue(notes.filter(severity="DANGER", title="Payment overdue").exists())
        summary = services.household_summary(self.hh_a, date(2026, 12, 6))
        self.assertEqual(summary["alert"], AlertLevel.OVERDUE)
        # November (overdue) + December (current) are both open
        self.assertEqual(Decimal(summary["outstanding_amount"]), Decimal("6000"))

    def test_mobile_money_payment_settles_bill(self):
        bill, _ = services.issue_bill(self.hh_a)
        r = client_for(self.user_a).post(f"/api/billing/bills/{bill.id}/pay/", {"method": "MTN_MOMO", "phone_number": "0788 123 456"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["status"], "SUCCESSFUL")
        self.assertEqual(r.data["phone_number"], "+250788123456")
        bill.refresh_from_db()
        self.assertEqual(bill.status, MonthlyBill.Status.PAID)
        self.assertEqual(bill.balance, 0)
        self.assertTrue(Notification.objects.filter(recipient=self.user_a, title="Payment received").exists())
        # paying twice is refused
        r = client_for(self.user_a).post(f"/api/billing/bills/{bill.id}/pay/", {"method": "MTN_MOMO", "phone_number": "0788123456"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_declined_and_invalid_payments(self):
        bill, _ = services.issue_bill(self.hh_a)
        c = client_for(self.user_a)
        r = c.post(f"/api/billing/bills/{bill.id}/pay/", {"method": "MTN_MOMO", "phone_number": "0788120000"}, format="json")
        self.assertEqual(r.status_code, 402)
        self.assertEqual(Payment.objects.get().status, Payment.Status.FAILED)
        r = c.post(f"/api/billing/bills/{bill.id}/pay/", {"method": "AIRTEL_MONEY", "phone_number": "0788123456"}, format="json")
        self.assertEqual(r.status_code, 400)  # MTN number with Airtel
        r = c.post(f"/api/billing/bills/{bill.id}/pay/", {"method": "CASH"}, format="json")
        self.assertEqual(r.status_code, 400)  # households cannot self-record cash
        bill.refresh_from_db()
        self.assertTrue(bill.is_open)

    def test_staff_records_cash_and_scoping(self):
        bill_a, _ = services.issue_bill(self.hh_a)
        bill_b, _ = services.issue_bill(self.hh_b)
        manager = f.user(Role.ZONE_MANAGER)
        f.assign(manager, self.zone_a, "ZONE_MANAGER")
        mc = client_for(manager)
        self.assertEqual({b["id"] for b in mc.get("/api/billing/bills/").data["results"]}, {bill_a.id})
        self.assertEqual(mc.post(f"/api/billing/bills/{bill_b.id}/pay/", {"method": "CASH"}, format="json").status_code, 404)
        r = mc.post(f"/api/billing/bills/{bill_a.id}/pay/", {"method": "CASH", "reference": "RCPT-7"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["recorded_by_name"], manager.display_name)
        # a household only sees its own bills
        ids = {b["id"] for b in client_for(self.user_a).get("/api/billing/bills/").data["results"]}
        self.assertEqual(ids, {bill_a.id})
        # collectors have no billing access
        self.assertEqual(client_for(f.user(Role.WASTE_COLLECTOR)).get("/api/billing/bills/").data["count"], 0)

    def test_summary_endpoint_and_dashboard(self):
        c = client_for(self.user_a)
        s = c.get("/api/billing/summary/").data
        self.assertTrue(s["linked"])
        self.assertEqual(s["monthly_fee"], "3000.00")
        self.assertEqual(s["alert"], AlertLevel.DUE)
        d = c.get("/api/dashboard/summary/").data
        self.assertEqual(d["billing"]["alert"], AlertLevel.DUE)
        self.assertEqual(d["household"]["id"], self.hh_a.id)
        admin = f.user(Role.ADMIN)
        totals = client_for(admin).get("/api/billing/summary/").data
        self.assertEqual(totals["bills"], 1)

    def test_health_endpoint_is_public(self):
        r = APIClient().get("/api/health/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["status"], "ok")
