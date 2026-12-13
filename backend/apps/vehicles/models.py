from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.codes import CodedModel
from apps.core.models import TimeStampedModel


class Vehicle(CodedModel, TimeStampedModel):
    CODE_PREFIX = "VEH"

    class VehicleType(models.TextChoices):
        COMPACTOR = "COMPACTOR", "Compactor truck"
        TIPPER = "TIPPER", "Tipper truck"
        PICKUP = "PICKUP", "Pickup"
        TRICYCLE = "TRICYCLE", "Motor tricycle"

    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Available"
        ASSIGNED = "ASSIGNED", "Assigned"
        ON_ROUTE = "ON_ROUTE", "On route"
        COLLECTING = "COLLECTING", "Collecting"
        UNAVAILABLE = "UNAVAILABLE", "Unavailable"
        MAINTENANCE = "MAINTENANCE", "Maintenance"

    registration_number = models.CharField(max_length=20, unique=True)
    vehicle_type = models.CharField(max_length=12, choices=VehicleType.choices, default=VehicleType.COMPACTOR)
    capacity_kg = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AVAILABLE, db_index=True)
    home_zone = models.ForeignKey("zones.Zone", on_delete=models.SET_NULL, null=True, blank=True, related_name="vehicles")
    gps_device_id = models.CharField(max_length=60, blank=True)
    last_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_location_at = models.DateTimeField(null=True, blank=True)
    last_maintenance_date = models.DateField(null=True, blank=True)
    next_maintenance_date = models.DateField(null=True, blank=True)
    maintenance_notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["registration_number"]

    def __str__(self):
        return f"{self.registration_number} ({self.get_vehicle_type_display()})"

    @property
    def current_driver(self):
        assignment = self.assignments.filter(is_active=True).select_related("driver").first()
        return assignment.driver if assignment else None


class DriverProfile(TimeStampedModel):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="driver_profile", limit_choices_to={"role": "DRIVER"}
    )
    license_number = models.CharField(max_length=40, unique=True)
    license_expiry = models.DateField(null=True, blank=True)
    is_available = models.BooleanField(default=True)

    def __str__(self):
        return f"Driver {self.user}"

    @property
    def current_vehicle(self):
        assignment = self.user.vehicle_assignments.filter(is_active=True).select_related("vehicle").first()
        return assignment.vehicle if assignment else None


class VehicleAssignment(TimeStampedModel):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="assignments")
    driver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_assignments")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-starts_at"]
        constraints = [
            models.UniqueConstraint(fields=["vehicle"], condition=Q(is_active=True), name="uniq_active_vehicle_assignment"),
            models.UniqueConstraint(fields=["driver"], condition=Q(is_active=True), name="uniq_active_driver_assignment"),
        ]

    def __str__(self):
        return f"{self.driver} drives {self.vehicle}"


class DisposalFacility(CodedModel, TimeStampedModel):
    """Processing, composting, recycling or disposal destination for truck deliveries."""

    CODE_PREFIX = "FAC"

    class FacilityType(models.TextChoices):
        COMPOSTING = "COMPOSTING", "Composting plant"
        RECYCLING = "RECYCLING", "Recycling centre"
        LANDFILL = "LANDFILL", "Landfill"
        TRANSFER_STATION = "TRANSFER_STATION", "Transfer station"

    name = models.CharField(max_length=150, unique=True)
    facility_type = models.CharField(max_length=20, choices=FacilityType.choices)
    accepts_perishable = models.BooleanField(default=True)
    accepts_non_perishable = models.BooleanField(default=True)
    address_line = models.CharField(max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "disposal facilities"

    def __str__(self):
        return self.name

    def accepts(self, waste_type):
        return self.accepts_perishable if waste_type == "PERISHABLE" else self.accepts_non_perishable
