from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.codes import CodedModel
from apps.core.models import TimeStampedModel


class Household(CodedModel, TimeStampedModel):
    CODE_PREFIX = "HH"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        INACTIVE = "INACTIVE", "Inactive"
        SUSPENDED = "SUSPENDED", "Suspended"

    name = models.CharField(max_length=150, help_text="Household name")
    representative_name = models.CharField(max_length=150, blank=True)
    contact_number = models.CharField(max_length=20)
    email = models.EmailField(blank=True)
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, related_name="households")
    village = models.ForeignKey(
        "locations.Village", on_delete=models.PROTECT, related_name="households", null=True, blank=True
    )
    address_line = models.CharField(max_length=255, blank=True, help_text="House number / street / landmark")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    registration_date = models.DateField(auto_now_add=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    registered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["zone", "status"])]

    def __str__(self):
        return f"{self.name} ({self.code})" if self.code else self.name

    @property
    def cell(self):
        return self.village.cell if self.village_id else None

    @property
    def sector(self):
        return self.cell.sector if self.cell else None

    @property
    def district(self):
        return self.sector.district if self.sector else None

    @property
    def province(self):
        return self.district.province if self.district else None

    @property
    def primary_user(self):
        member = self.members.filter(is_primary=True, is_active=True).select_related("user").first()
        return member.user if member else None


class HouseholdMember(TimeStampedModel):
    """User accounts that may view a household. At most one active primary account."""

    household = models.ForeignKey(Household, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="household_memberships")
    is_primary = models.BooleanField(default=False)
    relationship = models.CharField(max_length=60, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["household", "user"], name="uniq_household_member"),
            models.UniqueConstraint(
                fields=["household"],
                condition=Q(is_primary=True, is_active=True),
                name="uniq_primary_household_member",
            ),
        ]

    def __str__(self):
        return f"{self.user} @ {self.household}"


class HouseholdRegistration(CodedModel, TimeStampedModel):
    """A household that signed up in the mobile app and waits for an administrator to approve it.

    Approving creates the Household, links the account as primary member and creates both bins;
    collection requests are then assigned to the bin's / zone's collectors automatically.
    """

    CODE_PREFIX = "REG"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Waiting for approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="household_registration")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    household_name = models.CharField(max_length=150)
    representative_name = models.CharField(max_length=150, blank=True)
    contact_number = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    zone = models.ForeignKey("zones.Zone", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                             help_text="Chosen by the household, or found from its GPS location")
    village = models.ForeignKey("locations.Village", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    address_line = models.CharField(max_length=255, blank=True, help_text="House number / street / landmark")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    notes = models.TextField(blank=True)
    household = models.ForeignKey(Household, on_delete=models.SET_NULL, null=True, blank=True, related_name="registrations")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True, help_text="Last (re)submission")

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.code or 'REG'} {self.household_name} ({self.status})"
