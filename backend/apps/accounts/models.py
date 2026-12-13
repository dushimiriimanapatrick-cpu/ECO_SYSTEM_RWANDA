from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models

from apps.core.models import TimeStampedModel


class Role(models.TextChoices):
    SUPER_ADMIN = "SUPER_ADMIN", "Super Admin"
    ADMIN = "ADMIN", "Admin"
    PLATFORM_STAFF = "PLATFORM_STAFF", "Platform Staff"
    ZONE_MANAGER = "ZONE_MANAGER", "Zone Manager"
    WASTE_COLLECTOR = "WASTE_COLLECTOR", "Waste Collector"
    MAIN_BIN_MANAGER = "MAIN_BIN_MANAGER", "Main Bin Manager"
    DRIVER = "DRIVER", "Driver"
    HOUSEHOLD = "HOUSEHOLD", "Household User"


ADMIN_ROLES = {Role.SUPER_ADMIN, Role.ADMIN}
MONITOR_ROLES = ADMIN_ROLES | {Role.PLATFORM_STAFF}
FIELD_ROLES = {Role.WASTE_COLLECTOR, Role.MAIN_BIN_MANAGER, Role.DRIVER}


class EcoUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("role", Role.SUPER_ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    """Platform account. ``role`` drives RBAC; ``is_active`` is used for suspension (no hard delete)."""

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.HOUSEHOLD, db_index=True)
    phone_number = models.CharField(max_length=20, blank=True)
    must_change_password = models.BooleanField(default=False)
    suspended_reason = models.CharField(max_length=255, blank=True)

    objects = EcoUserManager()

    class Meta:
        ordering = ["first_name", "last_name", "username"]

    def __str__(self):
        return self.get_full_name() or self.username

    # role helpers -------------------------------------------------------
    @property
    def is_super_admin(self):
        return self.role == Role.SUPER_ADMIN

    @property
    def is_admin_role(self):
        return self.role in ADMIN_ROLES

    @property
    def is_monitor_role(self):
        """Admins and platform staff see every zone."""
        return self.role in MONITOR_ROLES

    @property
    def display_name(self):
        return self.get_full_name() or self.username


class UserProfile(TimeStampedModel):
    class Language(models.TextChoices):
        ENGLISH = "en", "English"
        KINYARWANDA = "rw", "Kinyarwanda"
        FRENCH = "fr", "French"

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    national_id = models.CharField(max_length=30, blank=True)
    address = models.CharField(max_length=255, blank=True)
    preferred_language = models.CharField(max_length=2, choices=Language.choices, default=Language.ENGLISH)
    avatar = models.FileField(upload_to="avatars/", blank=True, null=True)
    location_sharing_enabled = models.BooleanField(
        default=False, help_text="User consented to share live location (collectors/drivers only)."
    )
    last_known_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_known_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_location_at = models.DateTimeField(null=True, blank=True)
    receive_email_notifications = models.BooleanField(default=True)
    receive_push_notifications = models.BooleanField(default=True)

    def __str__(self):
        return f"Profile of {self.user}"


class PasswordResetCode(TimeStampedModel):
    """One-time 6-digit code e-mailed for "Forgot password" (only a hash is stored)."""

    MAX_ATTEMPTS = 5

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_reset_codes")
    code_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Reset code for {self.user} (expires {self.expires_at:%Y-%m-%d %H:%M})"
