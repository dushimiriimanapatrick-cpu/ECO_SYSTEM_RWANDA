"""Telemetry ingestion shared by the MQTT listener and the HTTP ingest endpoint.

Pipeline: parse -> authenticate device -> verify device/bin/zone assignment ->
dedupe -> validate measurements -> store SensorReading -> update bin -> alerts.
Nothing a device claims (bin_id, zone_id, waste_type) is trusted without checking
it against the registry (prompt §8).
"""
import json
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.bins import services as bin_services
from apps.bins.models import WORKFLOW_STATUSES, Bin, BinStatus
from apps.core.models import get_setting
from apps.notifications import services as notify

from .models import DeviceEvent, IoTDevice, SensorReading

logger = logging.getLogger("ecosmart.iot")
D = SensorReading.Disposition


@dataclass
class IngestResult:
    accepted: bool
    disposition: str
    issues: list = field(default_factory=list)
    reading: SensorReading | None = None
    duplicate: bool = False
    device: IoTDevice | None = None
    collection_request: object = None
    detail: str = ""

    def as_dict(self):
        return {
            "accepted": self.accepted,
            "disposition": self.disposition,
            "issues": self.issues,
            "duplicate": self.duplicate,
            "reading_id": self.reading.pk if self.reading else None,
            "bin_status": self.reading.bin.status if self.reading and self.reading.bin_id else None,
            "collection_request": getattr(self.collection_request, "code", None),
            "detail": self.detail,
        }


class TopicInfo:
    """Parsed ``ecosmart/zones/{zone}/bins/{bin}/{kind}`` or ``ecosmart/devices/{device}/{kind}``."""

    def __init__(self, zone_code=None, bin_code=None, device_id=None, kind=None):
        self.zone_code, self.bin_code, self.device_id, self.kind = zone_code, bin_code, device_id, kind

    @classmethod
    def parse(cls, topic, prefix="ecosmart"):
        parts = topic.strip("/").split("/")
        if len(parts) == 6 and parts[0] == prefix and parts[1] == "zones" and parts[3] == "bins":
            return cls(zone_code=parts[2], bin_code=parts[4], kind=parts[5])
        if len(parts) == 4 and parts[0] == prefix and parts[1] == "devices":
            return cls(device_id=parts[2], kind=parts[3])
        return None


# ------------------------------------------------------------------ helpers
def _decimal(payload, key, issues, required=False):
    value = payload.get(key)
    if value is None or value == "":
        if required:
            issues.append(f"missing_{key}")
        return None
    if isinstance(value, bool):
        issues.append(f"invalid_{key}")
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        issues.append(f"invalid_{key}")
        return None
    if not result.is_finite():
        issues.append(f"invalid_{key}")
        return None
    return result


def parse_payload(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Payload must be a JSON object")
    return data


def _event(device, event_type, message, payload=None, topic="", claimed=""):
    return DeviceEvent.objects.create(
        device=device, event_type=event_type, message=message[:500], payload=payload or {}, topic=topic[:255],
        claimed_device_id=(claimed or "")[:50],
    )


def _reject_unknown(message, payload, topic, claimed):
    _event(None, DeviceEvent.EventType.AUTH_FAILURE, message, payload, topic, claimed)
    logger.warning("Telemetry rejected (%s): %s", claimed or "?", message)
    return IngestResult(False, D.REJECTED, ["device_not_authorised"], detail=message)


def mark_seen(device, payload, now=None):
    """Update connectivity fields; emits ONLINE event when a device (re)appears."""
    now = now or timezone.now()
    was = device.connection_status
    device.last_seen_at = now
    device.connection_status = IoTDevice.ConnectionStatus.ONLINE
    battery = payload.get("battery_percentage")
    if isinstance(battery, (int, float)) and 0 <= battery <= 100:
        device.battery_percentage = int(battery)
    rssi = payload.get("rssi")
    if isinstance(rssi, (int, float)) and -150 <= rssi <= 0:
        device.signal_rssi = int(rssi)
    if payload.get("firmware_version"):
        device.firmware_version = str(payload["firmware_version"])[:30]
    apply_power_info(device, payload)
    health = {k: payload[k] for k in ("uptime_s", "free_heap", "wifi_reconnects", "mqtt_reconnects", "sensor_errors", "buffered") if k in payload}
    if health:
        device.health = health
    device.save()
    if was != IoTDevice.ConnectionStatus.ONLINE:
        _event(device, DeviceEvent.EventType.ONLINE, f"{device.device_id} is online (was {was}).")
        DeviceEvent.objects.filter(device=device, event_type=DeviceEvent.EventType.OFFLINE, resolved_at__isnull=True).update(resolved_at=now)
        if device.bin_id and device.bin.status == BinStatus.OFFLINE:
            bin_services.set_workflow_status(device.bin, device.bin.level_status)


def _num(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        d = Decimal(str(value))
    except Exception:
        return None
    return d if low <= d <= high else None


def apply_power_info(device, payload):
    """Solar / battery fields reported by the node (see firmware power management)."""
    source = str(payload.get("power_source") or "").upper()
    if source in IoTDevice.PowerSource.values:
        device.power_source = source
    bv = _num(payload.get("battery_voltage"), Decimal("0"), Decimal("9.99"))
    if bv is not None:
        device.battery_voltage = bv.quantize(Decimal("0.01"))
    sv = _num(payload.get("solar_voltage"), Decimal("0"), Decimal("99"))
    if sv is not None:
        device.solar_voltage = sv.quantize(Decimal("0.01"))
    if isinstance(payload.get("charging"), bool):
        device.is_charging = payload["charging"]
    mode = str(payload.get("power_mode") or "").upper()
    if mode in IoTDevice.PowerMode.values:
        device.power_mode = mode


def _authenticate(payload, topic_info, authenticated_device, topic):
    device_id = str(payload.get("device_id") or "").strip()
    if topic_info and topic_info.device_id and topic_info.device_id != device_id:
        return None, _reject_unknown("device_id does not match topic", payload, topic, device_id)
    if not device_id:
        return None, _reject_unknown("missing device_id", payload, topic, "")
    if authenticated_device is not None and authenticated_device.device_id != device_id:
        return None, _reject_unknown("payload device_id differs from authenticated device", payload, topic, device_id)
    device = authenticated_device or IoTDevice.objects.select_related("bin__zone").filter(device_id=device_id).first()
    if device is None or not device.is_active:
        return None, _reject_unknown("unknown or inactive device", payload, topic, device_id)
    bin_obj = device.bin
    if bin_obj is None or not bin_obj.is_active:
        _event(device, DeviceEvent.EventType.AUTH_FAILURE, "device has no active bin assignment", payload, topic)
        return None, IngestResult(False, D.REJECTED, ["device_not_assigned"], device=device, detail="device has no active bin")
    # verify every claim against the registry
    claims = {
        "bin_id": (payload.get("bin_id"), bin_obj.code),
        "zone_id": (payload.get("zone_id"), bin_obj.zone.code),
        "waste_type": (payload.get("waste_type"), bin_obj.waste_type),
    }
    if topic_info and topic_info.bin_code:
        claims["topic_bin"] = (topic_info.bin_code, bin_obj.code)
        claims["topic_zone"] = (topic_info.zone_code, bin_obj.zone.code)
    mismatches = [name for name, (claimed, actual) in claims.items() if claimed not in (None, "") and str(claimed) != str(actual)]
    if mismatches:
        msg = f"assignment mismatch: {', '.join(mismatches)}"
        _event(device, DeviceEvent.EventType.AUTH_FAILURE, msg, payload, topic)
        return None, IngestResult(False, D.REJECTED, ["assignment_mismatch"] + mismatches, device=device, detail=msg)
    return device, None


# ------------------------------------------------------------------ telemetry
def ingest_telemetry(raw_payload, source=SensorReading.Source.MQTT, topic="", authenticated_device=None):
    try:
        payload = parse_payload(raw_payload)
    except (ValueError, UnicodeDecodeError) as exc:
        _event(None, DeviceEvent.EventType.INVALID_MESSAGE, f"Unparseable payload: {exc}", {"raw": str(raw_payload)[:400]}, topic)
        return IngestResult(False, D.REJECTED, ["invalid_json"], detail=str(exc))

    topic_info = TopicInfo.parse(topic) if topic else None
    device, failure = _authenticate(payload, topic_info, authenticated_device, topic)
    if failure:
        return failure
    bin_obj = device.bin
    now = timezone.now()
    issues = []

    # ---- timestamp & dedupe
    recorded_at = None
    if payload.get("timestamp"):
        recorded_at = parse_datetime(str(payload["timestamp"]))
        if recorded_at is not None and timezone.is_naive(recorded_at):
            recorded_at = timezone.make_aware(recorded_at, dt_timezone.utc)
    if recorded_at is None:
        issues.append("missing_or_invalid_timestamp")
        recorded_at = now
    skew = get_setting("iot.max_clock_skew_seconds")
    future = recorded_at > now + timedelta(seconds=skew)
    message_id = str(payload.get("message_id") or "")[:64]
    duplicate_q = SensorReading.objects.filter(device=device)
    duplicate_q = duplicate_q.filter(message_id=message_id) if message_id else duplicate_q.filter(recorded_at=recorded_at)
    if duplicate_q.exists():
        mark_seen(device, payload, now)
        return IngestResult(False, D.REJECTED, ["duplicate_message"], duplicate=True, device=device, detail="duplicate")

    mark_seen(device, payload, now)

    # ---- measurements
    weight = _decimal(payload, "weight_kg", issues)
    distance = _decimal(payload, "distance_cm", issues)
    reported_fill = _decimal(payload, "fill_level", issues)
    temperature = _decimal(payload, "temperature_c", issues)
    battery = payload.get("battery_percentage") if isinstance(payload.get("battery_percentage"), int) else None
    rejected, flagged = [], []

    if payload.get("device_status") in {"SENSOR_ERROR", "ERROR"}:
        rejected.append("device_reported_sensor_error")
    if weight is None and distance is None and reported_fill is None:
        rejected.append("no_measurements")

    if weight is not None:
        if weight < Decimal("-0.5"):
            rejected.append("negative_weight")
        elif weight < 0:
            weight = Decimal("0")  # calibration noise around zero
        tolerance = get_setting("bin.weight_tolerance_percent") / Decimal("100")
        if weight > bin_obj.max_weight_kg * tolerance:
            flagged.append("weight_exceeds_capacity")
        weight = bin_services.q2(weight)

    fill = None
    if distance is not None:
        dist_tol = get_setting("bin.distance_tolerance_percent") / Decimal("100")
        if distance < 0:
            rejected.append("negative_distance")
        elif distance > bin_obj.height_cm * dist_tol:
            rejected.append("distance_out_of_range")
        else:
            fill = bin_services.compute_fill_level(bin_obj.height_cm, distance)
            if reported_fill is not None and abs(reported_fill - fill) > 10:
                issues.append("device_fill_differs_from_server_calculation")
    elif reported_fill is not None:
        if reported_fill < 0 or reported_fill > 100:
            rejected.append("fill_level_out_of_range")
        else:
            fill = bin_services.q2(reported_fill)

    if temperature is not None and not (Decimal("-20") <= temperature <= Decimal("90")):
        issues.append("temperature_out_of_range_ignored")
        temperature = None
    if future:
        flagged.append("timestamp_in_future")

    util = bin_services.compute_weight_utilization(weight, bin_obj.max_weight_kg) if weight is not None else None
    if rejected:
        disposition = D.REJECTED
    elif flagged:
        disposition = D.FLAGGED
    elif device.last_reading_at and recorded_at < device.last_reading_at:
        disposition = D.OUT_OF_ORDER
        issues.append("older_than_latest_reading")
    else:
        disposition = D.ACCEPTED
    all_issues = rejected + flagged + issues

    try:
        with transaction.atomic():
            reading = SensorReading.objects.create(
                device=device, bin=bin_obj, message_id=message_id, source=source, recorded_at=recorded_at,
                weight_kg=weight if "negative_weight" not in rejected else None, distance_cm=distance, fill_level_percent=fill,
                weight_utilization_percent=util, temperature_c=temperature, battery_percentage=battery,
                solar_voltage=_num(payload.get("solar_voltage"), Decimal("0"), Decimal("99")),
                is_charging=payload["charging"] if isinstance(payload.get("charging"), bool) else None,
                disposition=disposition, issues=all_issues, raw_payload=payload,
            )
    except IntegrityError:
        return IngestResult(False, D.REJECTED, ["duplicate_message"], duplicate=True, device=device, detail="duplicate")

    result = IngestResult(disposition == D.ACCEPTED, disposition, all_issues, reading=reading, device=device)
    if disposition == D.ACCEPTED:
        device.last_reading_at = recorded_at
        device.save(update_fields=["last_reading_at", "updated_at"])
        outcome = bin_services.apply_valid_reading(bin_obj, reading)
        result.collection_request = outcome["request"]
        reading.bin.refresh_from_db()
        _post_reading_alerts(device, bin_obj, reading)
    elif disposition in {D.REJECTED, D.FLAGGED}:
        _event(device, DeviceEvent.EventType.ABNORMAL_READING, f"Reading {disposition.lower()}: {', '.join(rejected + flagged)}", payload, topic)
        notify.abnormal_reading(device, rejected + flagged, timezone.localdate().isoformat())
    return result


def _post_reading_alerts(device, bin_obj, reading):
    day = timezone.localdate().isoformat()
    if reading.temperature_c is not None and bin_obj.waste_type == "PERISHABLE" and reading.temperature_c > get_setting("iot.temperature_alert_c"):
        notify.device_alert(device, "HIGH_TEMPERATURE", f"Temperature {reading.temperature_c} °C in bin {bin_obj.code}.", day)
    if device.battery_percentage is not None and device.battery_percentage <= get_setting("iot.low_battery_percent"):
        hint = ""
        if device.power_source == IoTDevice.PowerSource.SOLAR and not device.is_charging:
            hint = " The solar panel is not charging: check that it is clean, not shaded and connected."
        notify.device_alert(device, "LOW_BATTERY", f"Battery at {device.battery_percentage}%.{hint}", day)
    if device.power_mode == IoTDevice.PowerMode.CRITICAL:
        notify.device_alert(device, "POWER_CRITICAL", f"{device.device_id} battery is critical: it reports rarely until the sun recharges it.", day)


# ------------------------------------------------------------------ status / alerts topics
def ingest_status(raw_payload, topic="", authenticated_device=None):
    try:
        payload = parse_payload(raw_payload)
    except (ValueError, UnicodeDecodeError) as exc:
        _event(None, DeviceEvent.EventType.INVALID_MESSAGE, f"Unparseable status: {exc}", {}, topic)
        return IngestResult(False, D.REJECTED, ["invalid_json"])
    device, failure = _authenticate(payload, TopicInfo.parse(topic) if topic else None, authenticated_device, topic)
    if failure:
        return failure
    if payload.get("device_status") == "OFFLINE":
        # MQTT last-will: the broker saw the connection drop. This is recorded, but the
        # OFFLINE state itself is decided by the heartbeat threshold (a short Wi-Fi drop
        # must not immediately mark the bin offline).
        _event(device, DeviceEvent.EventType.STATUS, "Broker reported disconnect (last will)", payload, topic)
        return IngestResult(True, "LWT", device=device)
    previous_firmware = device.firmware_version
    mark_seen(device, payload)
    if payload.get("firmware_version") and payload["firmware_version"] != previous_firmware:
        _event(device, DeviceEvent.EventType.STATUS, f"Firmware reported {payload['firmware_version']}", payload, topic)
    if payload.get("device_status") == "SENSOR_ERROR":
        handle_alert(device, "SENSOR_ERROR", str(payload.get("detail", "")), payload, topic)
    return IngestResult(True, "STATUS", device=device)


def ingest_alert(raw_payload, topic="", authenticated_device=None):
    try:
        payload = parse_payload(raw_payload)
    except (ValueError, UnicodeDecodeError):
        return IngestResult(False, D.REJECTED, ["invalid_json"])
    device, failure = _authenticate(payload, TopicInfo.parse(topic) if topic else None, authenticated_device, topic)
    if failure:
        return failure
    mark_seen(device, payload)
    handle_alert(device, str(payload.get("alert", "UNKNOWN"))[:40], str(payload.get("detail", ""))[:300], payload, topic)
    return IngestResult(True, "ALERT", device=device)


def handle_alert(device, alert, detail, payload, topic=""):
    _event(device, DeviceEvent.EventType.ALERT, f"{alert}: {detail}", payload, topic)
    notify.device_alert(device, alert, detail, timezone.localdate().isoformat())


def dispatch_mqtt_message(topic, payload):
    """Route a raw MQTT message to the right handler (used by the listener)."""
    info = TopicInfo.parse(topic)
    if info is None:
        _event(None, DeviceEvent.EventType.INVALID_MESSAGE, "Unexpected topic", {"raw": payload[:400].decode("utf-8", "replace") if isinstance(payload, bytes) else str(payload)[:400]}, topic)
        return None
    if info.kind == "telemetry":
        return ingest_telemetry(payload, SensorReading.Source.MQTT, topic)
    if info.kind == "status":
        return ingest_status(payload, topic)
    if info.kind == "alerts":
        return ingest_alert(payload, topic)
    return None


# ------------------------------------------------------------------ heartbeat monitoring
def check_heartbeats(now=None):
    """Mark devices OFFLINE after the configured silence (not after a single late message)."""
    now = now or timezone.now()
    cutoff = now - timedelta(seconds=get_setting("iot.offline_after_seconds"))
    stale = IoTDevice.objects.filter(is_active=True, connection_status=IoTDevice.ConnectionStatus.ONLINE, last_seen_at__lt=cutoff)
    changed = []
    for device in stale.select_related("bin__zone"):
        device.connection_status = IoTDevice.ConnectionStatus.OFFLINE
        device.save(update_fields=["connection_status", "updated_at"])
        _event(device, DeviceEvent.EventType.OFFLINE, f"No message since {device.last_seen_at:%Y-%m-%d %H:%M:%S}")
        if device.bin_id:
            bin_obj = Bin.objects.get(pk=device.bin_id)
            if bin_obj.status not in WORKFLOW_STATUSES and bin_obj.status != BinStatus.COLLECTED:
                bin_services.set_workflow_status(bin_obj, BinStatus.OFFLINE)
        notify.device_offline(device)
        changed.append(device)
    return changed


def publish_command(device, command, params=None, actor=None):
    """Send a command (e.g. TARE, REPORT_NOW, SET_INTERVAL) to a device via MQTT."""
    from django.conf import settings

    from apps.audit.services import audit

    from .mqtt.client import publish

    allowed = {"TARE", "REPORT_NOW", "SET_INTERVAL", "REBOOT", "CALIBRATE", "BIN_EMPTIED", "SET_LED_THRESHOLDS"}
    if command not in allowed:
        from apps.core.exceptions import BusinessRuleError

        raise BusinessRuleError(f"Unsupported command. Allowed: {', '.join(sorted(allowed))}")
    topic = f"{settings.MQTT['TOPIC_PREFIX']}/devices/{device.device_id}/commands"
    body = {"command": command, "params": params or {}, "issued_at": timezone.now().isoformat()}
    ok, info = publish(topic, body)
    _event(device, DeviceEvent.EventType.COMMAND_SENT, f"{command} {'sent' if ok else 'FAILED: ' + info}", body, topic)
    audit("device.command", actor=actor, obj=device, changes={"command": command, "ok": ok})
    return ok, info


def set_led_thresholds(yellow, red, actor=None):
    """Save the LED traffic-light thresholds and send them over MQTT to every active device that has real
    LEDs (physical nodes and Wokwi circuits; not the automatic VS-… virtual sensors, which have none – the
    dashboard shows their colour from the same settings).

    Returns (sent, failed) device ids, or None when MQTT commands are switched off on this server (e.g. Render,
    which has no broker). A device that misses the command keeps its previous thresholds (stored in its flash).
    """
    from django.conf import settings

    from apps.audit.services import audit
    from apps.core.models import DEFAULT_SETTINGS, SystemSetting

    for key, value in (("iot.led.yellow_percent", yellow), ("iot.led.red_percent", red)):
        _default, value_type, category, description = DEFAULT_SETTINGS[key]
        row, _ = SystemSetting.objects.get_or_create(
            key=key, defaults={"value": str(value), "value_type": value_type, "category": category, "description": description},
        )
        row.value = str(value)
        row.updated_by = actor
        row.save()
    audit("iot.led_thresholds", actor=actor, changes={"yellow_percent": str(yellow), "red_percent": str(red)})
    if not getattr(settings, "MQTT_COMMANDS_ON_COLLECTION", True):
        return None
    sent, failed = [], []
    params = {"yellow_percent": float(yellow), "red_percent": float(red)}
    for device in IoTDevice.objects.filter(is_active=True).exclude(device_id__startswith="VS-"):
        ok, _info = publish_command(device, "SET_LED_THRESHOLDS", params, actor=actor)
        (sent if ok else failed).append(device.device_id)
    return sent, failed


# ------------------------------------------------------------------ device provisioning
def create_default_sensors(device):
    """Ultrasonic + weight (load cell or simulated) + temperature for perishable bins."""
    from .models import Sensor

    types = [Sensor.SensorType.ULTRASONIC,
             Sensor.SensorType.LOAD_CELL if device.mode == IoTDevice.Mode.PHYSICAL else Sensor.SensorType.SIMULATED_WEIGHT]
    if device.bin_id and device.bin.waste_type == "PERISHABLE":
        types.append(Sensor.SensorType.TEMPERATURE)
    for t in types:
        Sensor.objects.get_or_create(device=device, sensor_type=t)


def ensure_virtual_sensor(bin_obj, actor=None):
    """Give a bin without any device a virtual (SIMULATED) sensor so it can be simulated right away.

    Replaced automatically when a physical device is registered for the bin. Returns the device or None.
    """
    from apps.audit.services import audit

    if not get_setting("iot.auto_virtual_sensors") or not bin_obj.is_active:
        return None
    if IoTDevice.objects.filter(bin=bin_obj).exists():
        return None
    device_id = f"VS-{bin_obj.code}"
    stale = IoTDevice.objects.filter(device_id=device_id).first()  # e.g. left over from a replaced bin
    if stale is not None:
        stale.device_id = f"{device_id}-old-{stale.pk}"[:50]
        stale.save(update_fields=["device_id", "updated_at"])
    device = IoTDevice.objects.create(
        device_id=device_id, name=f"Virtual sensor · {bin_obj.code}", mode=IoTDevice.Mode.SIMULATED, bin=bin_obj,
        device_type=IoTDevice.DeviceType.MAIN_BIN_NODE if bin_obj.category == "MAIN" else IoTDevice.DeviceType.HOUSEHOLD_BIN_NODE,
        firmware_version="virtual",
    )
    create_default_sensors(device)
    audit("device.virtual_created", actor=actor, obj=device, changes={"bin": bin_obj.code})
    return device


def ensure_virtual_sensors(bins, actor=None):
    return [d for d in (ensure_virtual_sensor(b, actor) for b in bins) if d is not None]


def is_auto_virtual(device):
    """The automatic virtual sensor created with the bin (not a device registered by an administrator)."""
    return device.mode == IoTDevice.Mode.SIMULATED and device.device_id.startswith("VS-")


def can_replace(existing, new_mode):
    """A physical device replaces any simulated one; any registered device replaces the automatic virtual sensor."""
    return existing.mode == IoTDevice.Mode.SIMULATED and (new_mode == IoTDevice.Mode.PHYSICAL or is_auto_virtual(existing))


def retire_virtual_device(bin_obj, replacement=None, actor=None, new_mode=IoTDevice.Mode.PHYSICAL):
    """A device is registered for the bin: detach the simulated device it replaces (its history is kept)."""
    from apps.audit.services import audit

    for d in IoTDevice.objects.filter(bin=bin_obj, mode=IoTDevice.Mode.SIMULATED).exclude(pk=getattr(replacement, "pk", None)):
        if not can_replace(d, new_mode):
            continue
        d.bin, d.is_active = None, False
        d.save(update_fields=["bin", "is_active", "updated_at"])
        audit("device.virtual_retired", actor=actor, obj=d, changes={"bin": bin_obj.code, "replaced_by": getattr(replacement, "device_id", None)})
