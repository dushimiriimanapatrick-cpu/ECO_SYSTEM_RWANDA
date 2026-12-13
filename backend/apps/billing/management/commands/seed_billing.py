"""Demo billing data on top of an existing dataset (safe to run more than once).

    python manage.py seed_billing

* gives zones without a fee a demo fee (3000 / 2500 RWF ...);
* issues bills for the two previous months and the current month;
* pays most past bills with simulated mobile money, leaving a few unpaid so the
  reminder and OVERDUE payment alert can be seen (e.g. household1 and household7);
* runs the billing job (reminders / overdue alerts).
"""
import random
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.billing import services
from apps.billing.models import MonthlyBill, Payment
from apps.households.models import Household
from apps.zones.models import Zone

DEMO_FEES = [3000, 2500, 2000, 3500]
UNPAID_USERS = {"household1", "household7"}


class Command(BaseCommand):
    help = "Create demo monthly bills and payments (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Allow with DEBUG=False")

    def handle(self, *args, **o):
        if not settings.DEBUG and not o["force"]:
            raise CommandError("Refusing to seed demo billing data with DEBUG=False (use --force).")
        rng = random.Random(2026)
        today = timezone.localdate()
        this_month = today.replace(day=1)
        prev1 = (this_month - timedelta(days=1)).replace(day=1)
        prev2 = (prev1 - timedelta(days=1)).replace(day=1)
        with transaction.atomic():
            for i, zone in enumerate(Zone.objects.filter(monthly_fee__isnull=True).order_by("id")):
                zone.monthly_fee = DEMO_FEES[i % len(DEMO_FEES)]
                zone.save(update_fields=["monthly_fee", "updated_at"])
            created = 0
            for hh in Household.objects.filter(status=Household.Status.ACTIVE).select_related("zone"):
                usernames = set(hh.members.filter(is_active=True).values_list("user__username", flat=True))
                for period in (prev2, prev1, this_month):
                    bill, was_created = services.issue_bill(hh, period)
                    created += was_created
                    if bill is None or not was_created or period == this_month:
                        continue
                    leave_unpaid = period == prev1 and usernames & UNPAID_USERS
                    if leave_unpaid:
                        continue
                    method = rng.choice([Payment.Method.MTN_MOMO, Payment.Method.MTN_MOMO, Payment.Method.AIRTEL_MONEY])
                    phone = f"07{'8' if method == Payment.Method.MTN_MOMO else '2'}{rng.randint(1000000, 9999999)}"
                    payment = services.pay_bill(bill, user=hh.primary_user, method=method, phone_number=phone)
                    paid_at = timezone.make_aware(timezone.datetime.combine(period + timedelta(days=rng.randint(2, 26)), timezone.datetime.min.time())) + timedelta(hours=rng.randint(8, 19))
                    Payment.objects.filter(pk=payment.pk).update(paid_at=paid_at, created_at=paid_at)
                    MonthlyBill.objects.filter(pk=bill.pk).update(paid_at=paid_at)
        result = services.run_billing(today)
        self.stdout.write(self.style.SUCCESS(
            f"Bills created: {created}. Open bills checked: {result['bills_checked']}. "
            f"Overdue now: {MonthlyBill.objects.filter(status='OVERDUE').count()}. "
            f"Unpaid demo accounts: {', '.join(sorted(UNPAID_USERS))}."
        ))
