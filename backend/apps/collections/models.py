from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.bins.models import WasteType
from apps.core.codes import CodedModel
from apps.core.models import TimeStampedModel


class Priority(models.TextChoices):
    LOW = "LOW", "Low"
    NORMAL = "NORMAL", "Normal"
    HIGH = "HIGH", "High"
    URGENT = "URGENT", "Urgent"


class Trigger(models.TextChoices):
    AUTOMATIC = "AUTOMATIC", "Automatic (sensor threshold)"
    MANUAL = "MANUAL", "Manual"


class CollectionRequest(CodedModel, TimeStampedModel):
    """A request to empty one household bin."""

    CODE_PREFIX = "CR"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ASSIGNED = "ASSIGNED", "Assigned"
        ACCEPTED = "ACCEPTED", "Accepted"
        ON_THE_WAY = "ON_THE_WAY", "On the way"
        COLLECTED = "COLLECTED", "Collected"
        TRANSFERRED = "TRANSFERRED", "Transferred to main bin"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"
        FAILED = "FAILED", "Failed"

    # Requests in these states block a new request for the same bin.
    OPEN_STATUSES = ("PENDING", "ASSIGNED", "ACCEPTED", "ON_THE_WAY")
    FINAL_STATUSES = ("COMPLETED", "CANCELLED", "FAILED")

    bin = models.ForeignKey("bins.Bin", on_delete=models.PROTECT, related_name="collection_requests")
    household = models.ForeignKey("households.Household", on_delete=models.PROTECT, related_name="collection_requests")
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, related_name="collection_requests")
    waste_type = models.CharField(max_length=15, choices=WasteType.choices)
    weight_at_request_kg = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    fill_level_at_request = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.NORMAL)
    trigger = models.CharField(max_length=10, choices=Trigger.choices, default=Trigger.AUTOMATIC)
    trigger_reading = models.ForeignKey("iot.SensorReading", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    assigned_collector = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="assigned_collections"
    )
    deadline = models.DateTimeField(null=True, blank=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    collected_at = models.DateTimeField(null=True, blank=True)
    transferred_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    status_reason = models.CharField(max_length=255, blank=True, help_text="Cancellation / failure reason")
    verification_reading = models.ForeignKey(
        "iot.SensorReading", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="First sensor reading received after collection (verifies the bin was emptied)",
    )
    is_delayed = models.BooleanField(default=False, db_index=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["zone", "status"]), models.Index(fields=["assigned_collector", "status"])]
        constraints = [
            # Active-request uniqueness rule: at most one open request per bin (prompt §10).
            models.UniqueConstraint(
                fields=["bin"], condition=Q(status__in=("PENDING", "ASSIGNED", "ACCEPTED", "ON_THE_WAY")),
                name="uniq_open_collection_request_per_bin",
            )
        ]

    def __str__(self):
        return f"{self.code} ({self.status})"

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    @property
    def response_minutes(self):
        if self.collected_at:
            return round((self.collected_at - self.created_at).total_seconds() / 60, 1)
        return None


class CollectionTask(TimeStampedModel):
    """One assignment of a request to a collector (re-assignment creates a new task, history is kept)."""

    class Status(models.TextChoices):
        ASSIGNED = "ASSIGNED", "Assigned"
        ACCEPTED = "ACCEPTED", "Accepted"
        DECLINED = "DECLINED", "Declined"
        REASSIGNED = "REASSIGNED", "Re-assigned"
        DONE = "DONE", "Done"
        CANCELLED = "CANCELLED", "Cancelled"

    request = models.ForeignKey(CollectionRequest, on_delete=models.CASCADE, related_name="tasks")
    collector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="collection_tasks")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    auto_assigned = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ASSIGNED, db_index=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.request.code} -> {self.collector} ({self.status})"


class CollectionRecord(TimeStampedModel):
    """Ledger 1 of 4: waste collected from a household (the figure used for 'total waste collected')."""

    class WeightSource(models.TextChoices):
        SENSOR = "SENSOR", "Last sensor reading"
        MANUAL = "MANUAL", "Entered by collector"

    request = models.OneToOneField(CollectionRequest, on_delete=models.PROTECT, related_name="record")
    bin = models.ForeignKey("bins.Bin", on_delete=models.PROTECT, related_name="collection_records")
    household = models.ForeignKey("households.Household", on_delete=models.PROTECT, related_name="collection_records")
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, related_name="collection_records")
    collector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="collection_records")
    waste_type = models.CharField(max_length=15, choices=WasteType.choices, db_index=True)
    weight_kg = models.DecimalField(max_digits=8, decimal_places=2)
    weight_source = models.CharField(max_length=6, choices=WeightSource.choices)
    sensor_weight_kg = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    fill_level_before = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    collected_at = models.DateTimeField(db_index=True, help_text="When the collection happened (device/app time)")
    synced_at = models.DateTimeField(auto_now_add=True, help_text="When the server received it")
    client_event_id = models.CharField(max_length=64, unique=True, null=True, blank=True, help_text="Idempotency key from the mobile app")
    qr_verified = models.BooleanField(default=False)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-collected_at"]
        indexes = [models.Index(fields=["zone", "collected_at"]), models.Index(fields=["collector", "collected_at"])]

    def __str__(self):
        return f"{self.request.code}: {self.weight_kg} kg"


class CollectionSchedule(TimeStampedModel):
    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    zone = models.ForeignKey("zones.Zone", on_delete=models.CASCADE, related_name="schedules")
    waste_type = models.CharField(max_length=15, choices=WasteType.choices)
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["zone", "weekday", "start_time"]

    def __str__(self):
        return f"{self.zone} {self.get_weekday_display()} {self.start_time:%H:%M} {self.waste_type}"


class MainBinCollectionRequest(CodedModel, TimeStampedModel):
    """Truck pickup of a main collection bin."""

    CODE_PREFIX = "MBR"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending (bin full, awaiting manager)"
        TRUCK_REQUESTED = "TRUCK_REQUESTED", "Truck requested"
        ASSIGNED = "ASSIGNED", "Truck & driver assigned"
        ACCEPTED = "ACCEPTED", "Accepted by driver"
        ON_ROUTE = "ON_ROUTE", "Truck on route"
        PICKED_UP = "PICKED_UP", "Picked up"
        DELIVERED = "DELIVERED", "Delivered to facility"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"
        FAILED = "FAILED", "Failed"

    OPEN_STATUSES = ("PENDING", "TRUCK_REQUESTED", "ASSIGNED", "ACCEPTED", "ON_ROUTE")
    VEHICLE_LOAD_STATUSES = ("ASSIGNED", "ACCEPTED", "ON_ROUTE", "PICKED_UP")

    main_bin = models.ForeignKey("bins.Bin", on_delete=models.PROTECT, related_name="truck_requests")
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, related_name="main_bin_requests")
    waste_type = models.CharField(max_length=15, choices=WasteType.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    trigger = models.CharField(max_length=10, choices=Trigger.choices, default=Trigger.AUTOMATIC)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.HIGH)
    weight_at_request_kg = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    fill_level_at_request = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    truck_requested_at = models.DateTimeField(null=True, blank=True)
    vehicle = models.ForeignKey("vehicles.Vehicle", on_delete=models.PROTECT, null=True, blank=True, related_name="pickups")
    driver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="truck_pickups")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    assigned_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    departed_at = models.DateTimeField(null=True, blank=True)
    picked_up_at = models.DateTimeField(null=True, blank=True)
    pickup_weight_kg = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, help_text="Ledger 3: weight transported by the truck"
    )
    destination = models.ForeignKey("vehicles.DisposalFacility", on_delete=models.PROTECT, null=True, blank=True, related_name="deliveries")
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_weight_kg = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, help_text="Ledger 4: weight delivered to the facility"
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)
    is_delayed = models.BooleanField(default=False)
    status_reason = models.CharField(max_length=255, blank=True)
    client_event_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["main_bin"], condition=Q(status__in=("PENDING", "TRUCK_REQUESTED", "ASSIGNED", "ACCEPTED", "ON_ROUTE")),
                name="uniq_open_truck_request_per_main_bin",
            )
        ]

    def __str__(self):
        return f"{self.code} ({self.status})"

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES
