from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.codes import CodedModel
from apps.core.models import TimeStampedModel


class WasteType(models.TextChoices):
    PERISHABLE = "PERISHABLE", "Perishable"
    NON_PERISHABLE = "NON_PERISHABLE", "Non-perishable"


class BinStatus(models.TextChoices):
    EMPTY = "EMPTY", "Empty"
    NORMAL = "NORMAL", "Normal"
    FILLING = "FILLING", "Filling"
    ALMOST_FULL = "ALMOST_FULL", "Almost full"
    FULL = "FULL", "Full"
    COLLECTION_REQUESTED = "COLLECTION_REQUESTED", "Collection requested"
    COLLECTION_ASSIGNED = "COLLECTION_ASSIGNED", "Collection assigned"
    COLLECTED = "COLLECTED", "Collected (awaiting fresh reading)"
    OFFLINE = "OFFLINE", "Offline"
    MAINTENANCE = "MAINTENANCE", "Maintenance"


# Statuses that are set by workflows and must not be overwritten by a routine sensor reading.
WORKFLOW_STATUSES = {BinStatus.COLLECTION_REQUESTED, BinStatus.COLLECTION_ASSIGNED, BinStatus.MAINTENANCE}
LEVEL_STATUSES = {BinStatus.EMPTY, BinStatus.NORMAL, BinStatus.FILLING, BinStatus.ALMOST_FULL, BinStatus.FULL}


class MainCollectionPoint(CodedModel, TimeStampedModel):
    """A designated site in a zone where main collection bins are placed."""

    CODE_PREFIX = "MCP"

    name = models.CharField(max_length=150)
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, related_name="collection_points")
    village = models.ForeignKey("locations.Village", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    address_line = models.CharField(max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_collection_points",
        limit_choices_to={"role": "MAIN_BIN_MANAGER"},
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["zone", "name"]

    def __str__(self):
        return f"{self.name} ({self.code})" if self.code else self.name


class Bin(CodedModel, TimeStampedModel):
    CODE_PREFIX = "BIN"

    class Category(models.TextChoices):
        HOUSEHOLD = "HOUSEHOLD", "Household bin"
        MAIN = "MAIN", "Main collection bin"

    category = models.CharField(max_length=10, choices=Category.choices, db_index=True)
    waste_type = models.CharField(max_length=15, choices=WasteType.choices, db_index=True)
    label = models.CharField(max_length=120, blank=True)
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, related_name="bins")
    household = models.ForeignKey(
        "households.Household", on_delete=models.PROTECT, null=True, blank=True, related_name="bins"
    )
    collection_point = models.ForeignKey(
        MainCollectionPoint, on_delete=models.PROTECT, null=True, blank=True, related_name="bins"
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    assigned_collector = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_bins",
        limit_choices_to={"role": "WASTE_COLLECTOR"},
        help_text="Collector responsible for this household bin (must work in the bin's zone). When it is full the request "
                  "goes to this collector first, then to the zone's other collectors.",
    )

    # physical characteristics
    max_weight_kg = models.DecimalField(max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal("0.1"))])
    height_cm = models.DecimalField(
        max_digits=6, decimal_places=1, validators=[MinValueValidator(Decimal("1"))],
        help_text="Internal depth from the ultrasonic sensor to the bin floor",
    )
    volume_liters = models.DecimalField(max_digits=8, decimal_places=1, null=True, blank=True)

    # latest state (history lives in iot.SensorReading)
    current_weight_kg = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0"))
    fill_level_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    weight_utilization_percent = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0"))
    temperature_c = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=25, choices=BinStatus.choices, default=BinStatus.EMPTY, db_index=True)
    level_status = models.CharField(
        max_length=25, choices=BinStatus.choices, default=BinStatus.EMPTY,
        help_text="Status derived purely from the last valid reading (ignores workflow states)",
    )
    status_changed_at = models.DateTimeField(null=True, blank=True)
    last_reading_at = models.DateTimeField(null=True, blank=True)
    last_collected_at = models.DateTimeField(null=True, blank=True)

    # main bins: ledger weight received from transfers since the last truck pickup (used for reconciliation)
    ledger_weight_kg = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))

    is_active = models.BooleanField(default=True, db_index=True)
    installed_at = models.DateField(null=True, blank=True)
    decommissioned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["code"]
        indexes = [
            models.Index(fields=["zone", "category", "status"]),
            models.Index(fields=["household", "waste_type"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(category="HOUSEHOLD", collection_point__isnull=True)
                    | models.Q(category="MAIN", household__isnull=True)
                ),
                name="bin_category_owner_consistent",
            )
        ]

    def __str__(self):
        return f"{self.code} · {self.get_waste_type_display()}"

    def clean(self):
        if self.category == self.Category.HOUSEHOLD:
            if not self.household_id:
                raise ValidationError({"household": "Household bins must belong to a household."})
            if self.collection_point_id:
                raise ValidationError({"collection_point": "Household bins cannot belong to a collection point."})
            if self.zone_id and self.household.zone_id != self.zone_id:
                raise ValidationError({"zone": "Bin zone must match the household zone."})
        elif self.category == self.Category.MAIN:
            if not self.collection_point_id:
                raise ValidationError({"collection_point": "Main bins must be placed at a collection point."})
            if self.household_id:
                raise ValidationError({"household": "Main bins cannot belong to a household."})
            if self.zone_id and self.collection_point.zone_id != self.zone_id:
                raise ValidationError({"zone": "Bin zone must match the collection point zone."})

    @property
    def is_main(self):
        return self.category == self.Category.MAIN

    @property
    def device(self):
        return getattr(self, "iot_device", None)

    @property
    def color_state(self):
        """UI colour key: green / orange / red / gray (prompt §17)."""
        if self.status == BinStatus.OFFLINE:
            return "gray"
        if self.level_status == BinStatus.FULL or self.status in {BinStatus.FULL, BinStatus.COLLECTION_REQUESTED, BinStatus.COLLECTION_ASSIGNED}:
            return "red"
        if self.level_status == BinStatus.ALMOST_FULL:
            return "orange"
        return "green"


class BinAssignment(TimeStampedModel):
    """History of which household a bin was assigned to (bins can be replaced/re-issued)."""

    bin = models.ForeignKey(Bin, on_delete=models.PROTECT, related_name="assignments")
    household = models.ForeignKey("households.Household", on_delete=models.PROTECT, related_name="bin_assignments")
    assigned_at = models.DateTimeField()
    unassigned_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=255, blank=True)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-assigned_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["bin"], condition=models.Q(unassigned_at__isnull=True), name="uniq_open_bin_assignment"
            )
        ]

    def __str__(self):
        return f"{self.bin} -> {self.household}"
