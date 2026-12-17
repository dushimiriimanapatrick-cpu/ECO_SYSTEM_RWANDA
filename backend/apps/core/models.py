from decimal import Decimal

from django.core.cache import cache
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SystemSetting(TimeStampedModel):
    """Platform configuration editable by authorised administrators.

    Values are stored as text and converted with ``value_type``. Defaults live in
    ``DEFAULT_SETTINGS`` so the system works before anything is saved; saving a row
    overrides the default.
    """

    class ValueType(models.TextChoices):
        INTEGER = "int", "Integer"
        DECIMAL = "decimal", "Decimal"
        BOOLEAN = "bool", "Boolean"
        STRING = "str", "Text"

    key = models.CharField(max_length=100, unique=True)
    value = models.CharField(max_length=500)
    value_type = models.CharField(max_length=10, choices=ValueType.choices, default=ValueType.STRING)
    category = models.CharField(max_length=50, default="general")
    description = models.CharField(max_length=255, blank=True)
    updated_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["category", "key"]

    def __str__(self):
        return f"{self.key}={self.value}"

    def typed_value(self):
        return convert_setting(self.value, self.value_type)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        cache.delete(_cache_key(self.key))


# key: (default, type, category, description)
DEFAULT_SETTINGS = {
    "bin.threshold.empty": ("5", "decimal", "thresholds", "Fill level (%) at or below which a bin is EMPTY"),
    "bin.threshold.filling": ("50", "decimal", "thresholds", "Fill level (%) at which a bin becomes FILLING"),
    "bin.threshold.almost_full": ("80", "decimal", "thresholds", "Fill level (%) at which a bin becomes ALMOST_FULL"),
    "bin.threshold.full": ("95", "decimal", "thresholds", "Fill level (%) at which a bin becomes FULL and a collection request is raised"),
    "iot.led.yellow_percent": ("80", "decimal", "thresholds", "Bin LED (traffic light): GREEN below this fill level (%), YELLOW from it"),
    "iot.led.red_percent": ("95", "decimal", "thresholds", "Bin LED (traffic light): RED from this fill level (%)"),
    "bin.weight_tolerance_percent": ("110", "decimal", "validation", "Readings above this % of max weight are flagged for review"),
    "bin.distance_tolerance_percent": ("150", "decimal", "validation", "Ultrasonic distances above this % of bin height are rejected"),
    "iot.heartbeat_interval_seconds": ("60", "int", "iot", "Expected interval between device heartbeats"),
    "iot.offline_after_seconds": ("300", "int", "iot", "A device with no message for this long is marked OFFLINE"),
    "iot.max_clock_skew_seconds": ("300", "int", "iot", "Readings timestamped further than this in the future are flagged"),
    "iot.temperature_alert_c": ("45", "decimal", "iot", "Temperature (°C) above which an abnormal-temperature alert is raised"),
    "iot.low_battery_percent": ("15", "int", "iot", "Battery level (%) that raises a low-battery alert"),
    "iot.simulator_enabled": ("true", "bool", "iot", "Allow the dashboard sensor simulator (testing). Disable in production"),
    "iot.auto_virtual_sensors": ("true", "bool", "iot", "Give every new bin a virtual (simulated) sensor until a physical one is installed, so it can be simulated"),
    "collection.deadline_hours.household": ("24", "int", "collections", "Hours allowed to complete a household collection request"),
    "collection.deadline_hours.main_bin": ("12", "int", "collections", "Hours allowed to complete a main-bin truck collection"),
    "collection.auto_assign_collector": ("true", "bool", "collections", "Automatically assign the zone collector with the fewest open tasks"),
    "collection.auto_dispatch_trucks": ("true", "bool", "collections", "Full main bin: request a truck and assign the best available truck + driver automatically"),
    "collection.auto_reassign": ("true", "bool", "collections", "Give a task to another zone collector automatically when it is declined or not accepted in time"),
    "collection.accept_timeout_minutes": ("30", "int", "collections", "Minutes a collector has to accept a task: reminder after this time, re-assignment after twice this time"),
    "collection.transfer_reminder_hours": ("3", "int", "collections", "Remind the collector when collected waste is not transferred to a main bin after this many hours"),
    "collection.auto_complete_hours": ("6", "int", "collections", "Close a transferred request automatically after this many hours when no verification reading arrives"),
    "households.auto_approve_registrations": ("true", "bool", "collections", "A household that signs up in the app is registered at once and gets its two bins (no manual approval) when its zone is known"),
    "collection.escalate_delayed": ("true", "bool", "collections", "Raise a request to URGENT priority when it passes its deadline"),
    "automation.scheduler_enabled": ("true", "bool", "collections", "Run the automatic checks (re-assignment, reminders, truck dispatch, offline devices, billing) inside the web server every minute"),
    "transfer.reconciliation_tolerance_percent": ("10", "decimal", "collections", "Allowed difference between ledgers before a discrepancy is reported"),
    "notifications.email_enabled": ("false", "bool", "notifications", "Send e-mail copies of important notifications"),
    "notifications.push_enabled": ("true", "bool", "notifications", "Send FCM push notifications when FCM is configured"),
    "billing.enabled": ("true", "bool", "billing", "Issue a monthly waste-collection bill to every active household"),
    "billing.default_monthly_fee": ("2000", "decimal", "billing", "Monthly fee (RWF) for zones that have no fee of their own"),
    "billing.grace_days": ("5", "int", "billing", "Days into the next month before an unpaid bill becomes OVERDUE and the account shows a payment alert"),
}


def convert_setting(value, value_type):
    if value_type == "int":
        return int(value)
    if value_type == "decimal":
        return Decimal(str(value))
    if value_type == "bool":
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    return value


def _cache_key(key):
    return f"ecosmart:setting:{key}"


def get_setting(key):
    """Return the typed value of a setting (DB override or default)."""
    cached = cache.get(_cache_key(key))
    if cached is not None:
        return cached
    row = SystemSetting.objects.filter(key=key).first()
    if row:
        value = row.typed_value()
    elif key in DEFAULT_SETTINGS:
        default, value_type, *_ = DEFAULT_SETTINGS[key]
        value = convert_setting(default, value_type)
    else:
        raise KeyError(f"Unknown system setting: {key}")
    cache.set(_cache_key(key), value, 30)
    return value


def ensure_default_settings():
    for key, (default, value_type, category, description) in DEFAULT_SETTINGS.items():
        SystemSetting.objects.get_or_create(
            key=key,
            defaults={"value": default, "value_type": value_type, "category": category, "description": description},
        )
