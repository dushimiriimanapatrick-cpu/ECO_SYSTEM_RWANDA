from django.conf import settings
from django.db import models

from apps.core.codes import CodedModel
from apps.core.models import TimeStampedModel


class Complaint(CodedModel, TimeStampedModel):
    """Complaints and service requests raised by households (or staff on their behalf)."""

    CODE_PREFIX = "SR"

    class Kind(models.TextChoices):
        MISSED_COLLECTION = "MISSED_COLLECTION", "Missed collection"
        DAMAGED_BIN = "DAMAGED_BIN", "Damaged bin"
        SENSOR_PROBLEM = "SENSOR_PROBLEM", "Sensor problem"
        EXTRA_PICKUP = "EXTRA_PICKUP", "Extra pickup request"
        COLLECTOR_CONDUCT = "COLLECTOR_CONDUCT", "Collector conduct"
        OPERATIONAL = "OPERATIONAL", "Operational problem (staff)"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        RESOLVED = "RESOLVED", "Resolved"
        REJECTED = "REJECTED", "Rejected"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    subject = models.CharField(max_length=150)
    description = models.TextField()
    household = models.ForeignKey("households.Household", on_delete=models.PROTECT, null=True, blank=True, related_name="complaints")
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, null=True, blank=True, related_name="complaints")
    bin = models.ForeignKey("bins.Bin", on_delete=models.SET_NULL, null=True, blank=True, related_name="complaints")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="complaints")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN, db_index=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_complaints")
    resolution = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.code}: {self.subject}"
