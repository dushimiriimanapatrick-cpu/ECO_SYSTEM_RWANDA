from django.conf import settings
from django.db import models


class Notification(models.Model):
    class Category(models.TextChoices):
        BIN_ALERT = "BIN_ALERT", "Bin alert"
        COLLECTION = "COLLECTION", "Collection"
        TRANSFER = "TRANSFER", "Waste transfer"
        MAIN_BIN = "MAIN_BIN", "Main bin"
        TRUCK = "TRUCK", "Truck / driver"
        DEVICE = "DEVICE", "IoT device"
        SCHEDULE = "SCHEDULE", "Schedule"
        COMPLAINT = "COMPLAINT", "Complaint"
        BILLING = "BILLING", "Billing / payment"
        SYSTEM = "SYSTEM", "System"

    class Severity(models.TextChoices):
        INFO = "INFO", "Info"
        SUCCESS = "SUCCESS", "Success"
        WARNING = "WARNING", "Warning"
        DANGER = "DANGER", "Danger"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    title = models.CharField(max_length=150)
    message = models.TextField()
    category = models.CharField(max_length=12, choices=Category.choices, db_index=True)
    severity = models.CharField(max_length=8, choices=Severity.choices, default=Severity.INFO)
    related_bin = models.ForeignKey("bins.Bin", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    related_collection_request = models.ForeignKey(
        "waste_collections.CollectionRequest", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    related_main_bin_request = models.ForeignKey(
        "waste_collections.MainBinCollectionRequest", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    related_device = models.ForeignKey("iot.IoTDevice", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    dedupe_key = models.CharField(
        max_length=150, blank=True, db_index=True,
        help_text="Same key + recipient while unread/active is not sent twice",
    )
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    push_status = models.CharField(max_length=20, blank=True, help_text="SENT / NOT_CONFIGURED / NO_TOKEN / FAILED")
    email_status = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["recipient", "is_read", "-created_at"])]

    def __str__(self):
        return f"{self.recipient}: {self.title}"


class DeviceToken(models.Model):
    """Firebase Cloud Messaging registration token of a user's phone."""

    class Platform(models.TextChoices):
        ANDROID = "ANDROID", "Android"
        IOS = "IOS", "iOS"
        WEB = "WEB", "Web"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_tokens")
    token = models.CharField(max_length=512, unique=True)
    platform = models.CharField(max_length=8, choices=Platform.choices, default=Platform.ANDROID)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.user} {self.platform}"
