"""Billing rules: issue monthly bills, remind, flag overdue accounts and settle payments."""
import logging
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import audit
from apps.core.models import get_setting
from apps.notifications import services as notify

from .gateway import get_gateway, normalize_phone, phone_matches_method
from .models import AlertLevel, MonthlyBill, Payment

logger = logging.getLogger("ecosmart.billing")
Cat = notify.Cat
Sev = notify.Sev


# ------------------------------------------------------------------ dates
def today():
    return timezone.localdate()


def month_start(d):
    return d.replace(day=1)


def month_end(d):
    first_of_next = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first_of_next - timedelta(days=1)


def fmt_rwf(amount):
    return f"{Decimal(amount):,.0f} RWF"


# ------------------------------------------------------------------ issuing
def issue_bill(household, period=None):
    """Get or create the household's bill for the month containing ``period``.

    Returns ``(bill, created)``; ``bill`` is None when the zone fee is 0 (free zone).
    """
    period = month_start(period or today())
    existing = MonthlyBill.objects.filter(household=household, period=period).first()
    if existing:
        return existing, False
    amount = household.zone.effective_monthly_fee
    if amount <= 0:
        return None, False
    due = month_end(period)
    bill, created = MonthlyBill.objects.get_or_create(
        household=household, period=period,
        defaults={"zone": household.zone, "amount": amount, "due_date": due,
                  "grace_until": due + timedelta(days=get_setting("billing.grace_days"))},
    )
    return bill, created


def generate_bills(period=None, households=None):
    from apps.households.models import Household

    if households is None:
        households = Household.objects.filter(status=Household.Status.ACTIVE).select_related("zone")
    created = 0
    for hh in households:
        _, was_created = issue_bill(hh, period)
        created += was_created
    return created


# ------------------------------------------------------------------ reminders / overdue
def sync_bill(bill, on=None):
    """Advance an open bill through reminder → overdue and notify the household once per step."""
    on = on or today()
    if not bill.is_open:
        return bill
    level = bill.alert_level(on)
    fields = []
    recipients = notify.household_users(bill.household)
    if level in (AlertLevel.REMINDER, AlertLevel.OVERDUE) and not bill.reminder_sent_at:
        notify.notify(
            recipients, f"Waste fee for {bill.period_label} is unpaid",
            f"Your waste-collection fee of {fmt_rwf(bill.balance)} for {bill.period_label} was due on "
            f"{bill.due_date:%d %b %Y}. Please pay before {bill.grace_until:%d %b %Y} to avoid a payment alert on your account.",
            Cat.BILLING, Sev.WARNING, f"bill-reminder:{bill.pk}",
        )
        bill.reminder_sent_at = timezone.now()
        fields.append("reminder_sent_at")
    if level == AlertLevel.OVERDUE:
        if bill.status != MonthlyBill.Status.OVERDUE:
            bill.status = MonthlyBill.Status.OVERDUE
            fields.append("status")
        if not bill.overdue_alert_at:
            notify.notify(
                recipients, "Payment overdue",
                f"Your waste-collection fee for {bill.period_label} ({fmt_rwf(bill.balance)}) is overdue. "
                f"Please pay now in the ECOSMART app (Payments) to keep your account in good standing.",
                Cat.BILLING, Sev.DANGER, f"bill-overdue:{bill.pk}",
            )
            notify.notify(
                notify.zone_managers(bill.zone), "Household payment overdue",
                f"{bill.household.name} ({bill.household.code}) has not paid {bill.period_label} ({fmt_rwf(bill.balance)}).",
                Cat.BILLING, Sev.INFO, f"bill-overdue:{bill.pk}",
            )
            bill.overdue_alert_at = timezone.now()
            fields.append("overdue_alert_at")
    if fields:
        bill.save(update_fields=fields + ["updated_at"])
    return bill


def run_billing(on=None):
    """Periodic job: issue this month's bills and process reminders/overdue for past months."""
    if not get_setting("billing.enabled"):
        return {"bills_created": 0, "bills_checked": 0}
    on = on or today()
    created = generate_bills(on)
    checked = 0
    for bill in MonthlyBill.objects.filter(status__in=MonthlyBill.OPEN_STATUSES, due_date__lt=on).select_related("household", "zone"):
        sync_bill(bill, on)
        checked += 1
    return {"bills_created": created, "bills_checked": checked}


def sync_household(household, on=None):
    """Lazy version of run_billing for one household (works without the periodic job)."""
    on = on or today()
    if get_setting("billing.enabled") and household.status == household.Status.ACTIVE:
        issue_bill(household, on)
    for bill in household.bills.filter(status__in=MonthlyBill.OPEN_STATUSES, due_date__lt=on):
        sync_bill(bill, on)


# ------------------------------------------------------------------ summaries
ALERT_TEXT = {
    AlertLevel.NONE: ("All paid", "Thank you! Your waste-collection fees are up to date."),
    AlertLevel.DUE: ("Bill for this month", "Pay your monthly waste-collection fee any time before the end of the month."),
    AlertLevel.REMINDER: ("Payment reminder", "Last month's fee is unpaid. Please pay before the grace period ends."),
    AlertLevel.OVERDUE: ("Payment overdue", "Your account has an overdue waste-collection fee. Please pay now."),
}


def household_summary(household, on=None):
    from .api import MonthlyBillSerializer

    on = on or today()
    sync_household(household, on)
    open_bills = list(household.bills.filter(status__in=MonthlyBill.OPEN_STATUSES).order_by("period"))
    current = household.bills.filter(period=month_start(on)).first()
    level = max((b.alert_level(on) for b in open_bills), key=AlertLevel.ORDER.get, default=AlertLevel.NONE)
    title, message = ALERT_TEXT[level]
    outstanding = sum((b.balance for b in open_bills), Decimal("0"))
    if level == AlertLevel.OVERDUE:
        months = ", ".join(b.period_label for b in open_bills if b.alert_level(on) == AlertLevel.OVERDUE)
        message = f"Unpaid: {months}. Total due {fmt_rwf(outstanding)}. Please pay now to keep your account in good standing."
    elif level == AlertLevel.REMINDER:
        oldest = next(b for b in open_bills if b.alert_level(on) == AlertLevel.REMINDER)
        message = f"{oldest.period_label} is unpaid. Pay before {oldest.grace_until:%d %b} to avoid an overdue alert."
    paid_total = household.payments.filter(status=Payment.Status.SUCCESSFUL).order_by().values_list("amount", flat=True)
    return {
        "household": {"id": household.id, "code": household.code, "name": household.name},
        "zone": {"id": household.zone_id, "name": household.zone.name},
        "monthly_fee": str(household.zone.effective_monthly_fee),
        "currency": "RWF",
        "grace_days": get_setting("billing.grace_days"),
        "alert": level,
        "alert_title": title,
        "alert_message": message,
        "outstanding_amount": str(outstanding),
        "open_bills": MonthlyBillSerializer(open_bills, many=True, context={"today": on}).data,
        "current_bill": MonthlyBillSerializer(current, context={"today": on}).data if current else None,
        "total_paid": str(sum(paid_total, Decimal("0"))),
    }


def zone_summary(zone_ids, on=None):
    from django.db.models import Count, Q, Sum

    on = on or today()
    qs = MonthlyBill.objects.all() if zone_ids is None else MonthlyBill.objects.filter(zone_id__in=zone_ids)
    month = qs.filter(period=month_start(on))
    agg = month.aggregate(billed=Sum("amount"), collected=Sum("amount_paid"), bills=Count("id"),
                          paid=Count("id", filter=Q(status=MonthlyBill.Status.PAID)))
    overdue = qs.filter(status=MonthlyBill.Status.OVERDUE)
    return {
        "period": month_start(on).strftime("%B %Y"),
        "bills": agg["bills"] or 0,
        "paid_bills": agg["paid"] or 0,
        "billed_amount": str(agg["billed"] or 0),
        "collected_amount": str(agg["collected"] or 0),
        "overdue_bills": overdue.count(),
        "overdue_amount": str(overdue.aggregate(s=Sum("amount"))["s"] or 0),
        "currency": "RWF",
    }


# ------------------------------------------------------------------ payments
def pay_bill(bill, *, user, method, phone_number="", reference="", staff=False):
    """Settle the full balance of ``bill``. Mobile money goes through the gateway; cash/bank is staff-recorded."""
    if method not in Payment.Method.values:
        raise ValidationError({"method": "Unknown payment method."})
    if method in Payment.STAFF_METHODS and not staff:
        raise ValidationError({"method": "Cash and bank payments are recorded by ECOSMART staff."})
    phone = ""
    if method in Payment.MOBILE_METHODS:
        phone = normalize_phone(phone_number)
        if not phone:
            raise ValidationError({"phone_number": "Enter a valid Rwandan mobile number, e.g. 078 123 4567."})
        if not phone_matches_method(phone, method):
            raise ValidationError({"phone_number": f"This number is not a {Payment.Method(method).label} number."})

    with transaction.atomic():
        bill = MonthlyBill.objects.select_for_update().select_related("household", "zone").get(pk=bill.pk)
        if not bill.is_open or bill.balance <= 0:
            raise ValidationError({"detail": f"The bill for {bill.period_label} is already settled."})
        amount = bill.balance
        payment = Payment(bill=bill, household=bill.household, amount=amount, method=method, phone_number=phone,
                          paid_by=None if staff else user, recorded_by=user if staff else None)
        if method in Payment.MOBILE_METHODS:
            result = get_gateway().charge(method=method, phone=phone, amount=amount,
                                          description=f"ECOSMART waste fee {bill.period_label} {bill.household.code}")
            payment.provider = result.provider
            payment.reference = result.reference
            if not result.success:
                payment.status = Payment.Status.FAILED
                payment.failure_reason = result.message
                payment.save()
                audit("billing.payment_failed", actor=user, obj=payment, changes={"bill": bill.code, "reason": result.message})
                return payment
        else:
            payment.provider = "manual"
            payment.reference = (reference or "").strip()[:80]
        payment.status = Payment.Status.SUCCESSFUL
        payment.paid_at = timezone.now()
        payment.save()
        bill.amount_paid += amount
        bill.status = MonthlyBill.Status.PAID
        bill.paid_at = payment.paid_at
        bill.save(update_fields=["amount_paid", "status", "paid_at", "updated_at"])
    audit("billing.payment_received", actor=user, obj=payment, changes={"bill": bill.code, "amount": str(amount), "method": method})
    notify.notify(
        notify.household_users(bill.household), "Payment received",
        f"We received {fmt_rwf(amount)} for {bill.period_label} ({payment.get_method_display()}, ref {payment.reference or payment.code}). Thank you!",
        Cat.BILLING, Sev.SUCCESS, f"payment:{payment.pk}",
    )
    return payment


def waive_bill(bill, *, user, reason):
    if not bill.is_open:
        raise ValidationError({"detail": "Only unpaid bills can be waived."})
    bill.status = MonthlyBill.Status.WAIVED
    bill.notes = reason[:255]
    bill.save(update_fields=["status", "notes", "updated_at"])
    audit("billing.bill_waived", actor=user, obj=bill, changes={"reason": reason})
    return bill
