"""Dashboard sensor simulator: create readings for testing without hardware.

Every simulated reading is a normal telemetry payload sent through ``ingest_telemetry``
(source MANUAL), so validation, bin status, collection requests, notifications, charts
and reports behave exactly as with a real ESP32 node.
"""
import math
import random
import uuid
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import audit
from apps.core.models import get_setting

from .models import IoTDevice, SensorReading
from .services import check_heartbeats, ingest_telemetry

# A full bin of household waste weighs roughly this fraction of the load-cell capacity.
WEIGHT_PER_FILL = Decimal("0.45")


def solar_voltage_at(when, cloudiness=None):
    """Simulated 6 V panel output: sine curve from 06:00 to 18:00 local time, 0 at night."""
    local = timezone.localtime(when)
    hour = local.hour + local.minute / 60
    if not 6 <= hour <= 18:
        return 0.0
    clouds = random.uniform(0.65, 1.0) if cloudiness is None else 1 - cloudiness
    return round(6.4 * math.sin(math.pi * (hour - 6) / 12) * clouds, 2)


def power_mode_for(battery):
    if battery is None:
        return None
    if battery < 10:
        return IoTDevice.PowerMode.CRITICAL
    if battery < 30:
        return IoTDevice.PowerMode.SAVER
    return IoTDevice.PowerMode.NORMAL


def build_payload(device, *, fill=None, distance=None, weight=None, temperature=None, battery=None,
                  solar_voltage=None, charging=None, sensor_error=False, timestamp=None, auto_weight=True):
    bin_obj = device.bin
    when = timestamp or timezone.now()
    payload = {
        "device_id": device.device_id, "bin_id": bin_obj.code, "zone_id": bin_obj.zone.code, "waste_type": bin_obj.waste_type,
        "timestamp": when.isoformat(), "message_id": f"sim-{uuid.uuid4().hex[:16]}", "firmware_version": "dashboard-simulator",
        "power_source": device.power_source or IoTDevice.PowerSource.SOLAR, "device_status": "ONLINE",
    }
    if fill is not None and distance is None:
        fill = max(Decimal("0"), min(Decimal("100"), Decimal(str(fill))))
        distance = bin_obj.height_cm * (1 - fill / 100)
    if distance is not None:
        payload["distance_cm"] = float(round(Decimal(str(distance)), 1))
    if weight is None and auto_weight and fill is not None:
        weight = bin_obj.max_weight_kg * fill / 100 * WEIGHT_PER_FILL * Decimal(str(random.uniform(0.9, 1.1)))
    if weight is not None:
        payload["weight_kg"] = float(round(Decimal(str(weight)), 2))
    if temperature is not None:
        payload["temperature_c"] = float(temperature)
    if battery is not None:
        battery = int(max(0, min(100, int(battery))))
        payload["battery_percentage"] = battery
        payload["battery_voltage"] = round(3.3 + 0.9 * battery / 100, 2)
        payload["power_mode"] = power_mode_for(battery)
    if solar_voltage is not None:
        payload["solar_voltage"] = float(solar_voltage)
        payload["charging"] = bool(charging) if charging is not None else float(solar_voltage) > 4.5
    elif charging is not None:
        payload["charging"] = bool(charging)
    if sensor_error:
        payload["device_status"] = "SENSOR_ERROR"
    return payload


def device_for(bin_obj, user):
    device = getattr(bin_obj, "iot_device", None)
    if device is None or not device.is_active:
        raise ValidationError({"bin": f"Bin {bin_obj.code} has no active IoT device. Register one in IoT devices first."})
    if device.mode == IoTDevice.Mode.PHYSICAL and not user.is_admin_role:
        raise ValidationError({"bin": "Only administrators can simulate readings for a physical device."})
    return device


def _result(device, result):
    data = result.as_dict()
    b = device.bin
    b.refresh_from_db()
    data.update({
        "device_id": device.device_id, "bin_id": b.id, "bin_code": b.code, "fill_level_percent": str(b.fill_level_percent),
        "current_weight_kg": str(b.current_weight_kg), "bin_status": b.status,
        "collection_request_id": getattr(result.collection_request, "pk", None),
    })
    return data


def simulate_reading(bin_obj, user, **values):
    device = device_for(bin_obj, user)
    auto_solar = values.pop("auto_solar", False)
    if values.get("solar_voltage") is None and auto_solar:
        values["solar_voltage"] = solar_voltage_at(values.get("timestamp") or timezone.now())
    result = ingest_telemetry(build_payload(device, **values), source=SensorReading.Source.MANUAL, authenticated_device=device)
    audit("iot.simulated_reading", actor=user, obj=device, changes={"bin": bin_obj.code, "disposition": result.disposition})
    return _result(device, result)


def simulate_history(bin_obj, user, *, from_fill, to_fill, hours=24, count=12, battery_start=90):
    """Readings spread over the last ``hours`` hours, fill rising linearly from ``from_fill`` to ``to_fill``."""
    count = max(2, min(int(count), 200))
    hours = max(1, min(int(hours), 24 * 30))
    device = device_for(bin_obj, user)
    now = timezone.now()
    start = now - timedelta(hours=hours)
    perishable = bin_obj.waste_type == "PERISHABLE"
    battery = float(battery_start)
    counts = {}
    last = None
    for i in range(count):
        when = start + (now - start) * i / (count - 1)
        fill = Decimal(str(from_fill)) + (Decimal(str(to_fill)) - Decimal(str(from_fill))) * i / (count - 1)
        solar = solar_voltage_at(when)
        battery = min(100.0, battery + 1.5) if solar > 4.5 else max(5.0, battery - 0.6)
        last = ingest_telemetry(build_payload(
            device, fill=fill, temperature=round(random.uniform(21, 31), 1) if perishable else None,
            battery=battery, solar_voltage=solar, timestamp=when,
        ), source=SensorReading.Source.MANUAL, authenticated_device=device)
        counts[last.disposition] = counts.get(last.disposition, 0) + 1
    audit("iot.simulated_history", actor=user, obj=device, changes={"bin": bin_obj.code, "count": count, "hours": hours})
    data = _result(device, last)
    data["readings_created"] = count
    data["by_disposition"] = counts
    return data


def simulate_zone(bins, user, *, min_fill=10, max_fill=100):
    """One random reading for every bin (with a simulated device) in ``bins``."""
    results = []
    for b in bins.select_related("zone", "iot_device"):
        device = getattr(b, "iot_device", None)
        if device is None or not device.is_active or device.mode != IoTDevice.Mode.SIMULATED:
            continue
        fill = round(random.uniform(float(min_fill), float(max_fill)), 1)
        now = timezone.now()
        result = ingest_telemetry(build_payload(
            device, fill=fill, temperature=round(random.uniform(21, 31), 1) if b.waste_type == "PERISHABLE" else None,
            battery=random.randint(35, 100), solar_voltage=solar_voltage_at(now), timestamp=now,
        ), source=SensorReading.Source.MANUAL, authenticated_device=device)
        results.append(_result(device, result))
    audit("iot.simulated_zone", actor=user, changes={"bins": len(results)})
    return {"readings_created": len(results),
            "collection_requests": [r["collection_request"] for r in results if r["collection_request"]],
            "results": results}


def force_offline(bin_obj, user):
    """Pretend the node stopped reporting (e.g. battery empty at night) and run the heartbeat check."""
    device = device_for(bin_obj, user)
    device.last_seen_at = timezone.now() - timedelta(seconds=get_setting("iot.offline_after_seconds") + 60)
    device.save(update_fields=["last_seen_at", "updated_at"])
    check_heartbeats()
    device.refresh_from_db()
    audit("iot.simulated_offline", actor=user, obj=device)
    bin_obj.refresh_from_db()
    return {"device_id": device.device_id, "connection_status": device.connection_status, "bin_status": bin_obj.status,
            "bin_code": bin_obj.code, "accepted": True, "disposition": "OFFLINE", "issues": []}
