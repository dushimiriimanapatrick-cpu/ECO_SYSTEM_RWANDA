from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.codes import CodedModel
from apps.core.models import TimeStampedModel


class Zone(CodedModel, TimeStampedModel):
    CODE_PREFIX = "ZONE"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        INACTIVE = "INACTIVE", "Inactive"
        PLANNED = "PLANNED", "Planned"

    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    district = models.ForeignKey(
        "locations.District", on_delete=models.PROTECT, related_name="zones", null=True, blank=True
    )
    sectors = models.ManyToManyField("locations.Sector", blank=True, related_name="zones")
    center_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    center_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    boundary_geojson = models.JSONField(null=True, blank=True, help_text="GeoJSON Polygon of the zone boundary")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    monthly_fee = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Monthly waste-collection fee (RWF) for households in this zone. Empty = platform default.",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})" if self.code else self.name

    @property
    def effective_monthly_fee(self):
        from decimal import Decimal

        from apps.core.models import get_setting

        return self.monthly_fee if self.monthly_fee is not None else Decimal(get_setting("billing.default_monthly_fee"))

    def active_users(self, assignment_role):
        from apps.accounts.models import User

        return User.objects.filter(
            is_active=True,
            zone_assignments__zone=self,
            zone_assignments__is_active=True,
            zone_assignments__assignment_role=assignment_role,
        ).distinct()


class ZoneAssignment(TimeStampedModel):
    """Links staff (zone managers, collectors, main-bin managers) to zones. Historic rows are kept."""

    class AssignmentRole(models.TextChoices):
        ZONE_MANAGER = "ZONE_MANAGER", "Zone Manager"
        WASTE_COLLECTOR = "WASTE_COLLECTOR", "Waste Collector"
        MAIN_BIN_MANAGER = "MAIN_BIN_MANAGER", "Main Bin Manager"

    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, related_name="assignments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="zone_assignments")
    assignment_role = models.CharField(max_length=20, choices=AssignmentRole.choices)
    is_active = models.BooleanField(default=True, db_index=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["zone", "assignment_role"]
        constraints = [
            models.UniqueConstraint(
                fields=["zone", "user", "assignment_role"],
                condition=Q(is_active=True),
                name="uniq_active_zone_assignment",
            )
        ]

    def __str__(self):
        return f"{self.user} -> {self.zone} ({self.get_assignment_role_display()})"
