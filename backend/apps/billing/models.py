"""Monthly waste-collection bills and the payments that settle them.

Rules (see services.py):
* every ACTIVE household gets one bill per calendar month; the amount is the fee of
  its zone at the time the bill is issued (``Zone.effective_monthly_fee``);
* the bill is due on the last day of the month;
* when the month ends unpaid the household is notified (``reminder``);
* ``billing.grace_days`` (default 5) days into the next month the bill becomes
  OVERDUE and the account shows a payment alert until it is paid.
"""
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.db import models

from apps.core.codes import CodedModel
from apps.core.models import TimeStampedModel


class AlertLevel:
    NONE = "none"          # nothing to pay
    DUE = "due"            # current month, can be paid until the end of the month
    REMINDER = "reminder"  # month ended without payment (grace period running)
    OVERDUE = "overdue"    # grace period over: account shows a payment alert

    ORDER = {NONE: 0, DUE: 1, REMINDER: 2, OVERDUE: 3}


class MonthlyBill(CodedModel, TimeStampedModel):
    CODE_PREFIX = "BILL"

    class Status(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        PAID = "PAID", "Paid"
        OVERDUE = "OVERDUE", "Overdue"
        WAIVED = "WAIVED", "Waived"

    OPEN_STATUSES = (Status.UNPAID, Status.OVERDUE)

    household = models.ForeignKey("households.Household", on_delete=models.PROTECT, related_name="bills")
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, related_name="bills")
    period = models.DateField(help_text="First day of the billed month")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UNPAID, db_index=True)
    due_date = models.DateField(help_text="Last day of the billed month")
    grace_until = models.DateField(help_text="After this date an unpaid bill is OVERDUE")
    paid_at = models.DateTimeField(null=True, blank=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    overdue_alert_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-period", "household__name"]
        constraints = [models.UniqueConstraint(fields=["household", "period"], name="uniq_bill_household_period")]
        indexes = [models.Index(fields=["status", "due_date"]), models.Index(fields=["zone", "period"])]

    def __str__(self):
        return f"{self.code or 'bill'} {self.household} {self.period_label}"

    @property
    def period_label(self):
        return self.period.strftime("%B %Y")

    @property
    def balance(self):
        return max(Decimal("0"), self.amount - self.amount_paid)

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    def alert_level(self, today=None):
        today = today or date.today()
        if not self.is_open or self.balance <= 0:
            return AlertLevel.NONE
        if today <= self.due_date:
            return AlertLevel.DUE
        if today <= self.grace_until:
            return AlertLevel.REMINDER
        return AlertLevel.OVERDUE


class Payment(CodedModel, TimeStampedModel):
    CODE_PREFIX = "PAY"

    class Method(models.TextChoices):
        MTN_MOMO = "MTN_MOMO", "MTN Mobile Money"
        AIRTEL_MONEY = "AIRTEL_MONEY", "Airtel Money"
        CASH = "CASH", "Cash (recorded by staff)"
        BANK = "BANK", "Bank transfer (recorded by staff)"

    MOBILE_METHODS = (Method.MTN_MOMO, Method.AIRTEL_MONEY)
    STAFF_METHODS = (Method.CASH, Method.BANK)

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUCCESSFUL = "SUCCESSFUL", "Successful"
        FAILED = "FAILED", "Failed"

    bill = models.ForeignKey(MonthlyBill, on_delete=models.PROTECT, related_name="payments")
    household = models.ForeignKey("households.Household", on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=15, choices=Method.choices)
    phone_number = models.CharField(max_length=20, blank=True)
    provider = models.CharField(max_length=30, blank=True)
    reference = models.CharField(max_length=80, blank=True, db_index=True, help_text="Provider transaction id / receipt number")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    failure_reason = models.CharField(max_length=255, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.code or 'payment'} {self.amount} RWF ({self.get_status_display()})"
