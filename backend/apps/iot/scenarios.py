"""Virtual sensor scenario simulator (Sensor simulator dashboard → Scenario control center).

The tester sets two independent values for every virtual sensor:

* the ACTUAL condition of the bin (fill percentage, ground truth), and
* the virtual SENSOR READING (FULL / NOT FULL).

A run compares them and classifies the sensor:

    actual FULL     + sensor FULL     -> FULL_BIN_DETECTED  (full-bin notification)
    actual FULL     + sensor NOT FULL -> MISSED_DETECTION   (shown as a sensor detection error, no full-bin notification)
    actual NOT FULL + sensor FULL     -> FALSE_POSITIVE     (sensor false-positive notification)
    actual NOT FULL + sensor NOT FULL -> NORMAL_OPERATION

Only active SIMULATED devices attached to an active bin take part; physical devices are never
touched. Every run is stored (SimulationRun + SimulationResult). Scenario notifications go through
the normal notification service with a dedupe key per "condition episode", so an unchanged
condition is not notified again on every run.

Platform feed (``apply_to_platform``, on by default): each virtual sensor also sends a normal
telemetry reading (source MANUAL) through ``ingest_telemetry``, exactly like an ESP32 node. The
platform only knows what the SENSOR says, so the reported level is:

    sensor FULL      -> 100 %  (a false positive makes the platform believe the bin is full)
    sensor NOT FULL  -> the actual level, capped just below the FULL threshold
                        (a missed detection leaves a full bin looking "not full")

Devices then appear ONLINE in IoT monitoring, and bin levels/status, charts, analytics and
automatic collection requests follow the simulated data. With the feed off, runs only write
simulation history (sandbox mode).

Continuous simulation runs on the server (``SimulationSession`` + a background thread), so it
keeps going for the chosen duration even when the simulator page is closed.
"""
import logging
import random
import threading
import time
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.audit.services import audit
from apps.core import scoping
from apps.core.models import get_setting
from apps.notifications import services as notify
from apps.notifications.models import Notification

from .models import (
    BinCondition, IoTDevice, SensorDetection, SensorReading, SimulationOutcome, SimulationResult, SimulationRun,
    SimulationSession, VirtualSensorState,
)

logger = logging.getLogger("ecosmart.iot.simulation")

O = SimulationOutcome
NS = SimulationResult.NotificationStatus
FULL_PERCENT = Decimal("100")
NEARLY_FULL_PERCENT = Decimal("80")

# percentage used when only a condition is given
CONDITION_DEFAULT_PERCENT = {
    BinCondition.EMPTY: Decimal("0"),
    BinCondition.PARTIALLY_FILLED: Decimal("50"),
    BinCondition.NEARLY_FULL: Decimal("90"),
    BinCondition.FULL: Decimal("100"),
}


# ------------------------------------------------------------------ pure rules
def condition_for(percent):
    p = Decimal(str(percent))
    if p <= 0:
        return BinCondition.EMPTY
    if p >= FULL_PERCENT:
        return BinCondition.FULL
    if p >= NEARLY_FULL_PERCENT:
        return BinCondition.NEARLY_FULL
    return BinCondition.PARTIALLY_FILLED


def classify(actual_percent, sensor_reading):
    """The four scenarios. The actual level and the sensor reading are never derived from each other."""
    actual_full = condition_for(actual_percent) == BinCondition.FULL
    sensor_full = sensor_reading == SensorDetection.FULL
    if actual_full and sensor_full:
        return O.FULL_BIN_DETECTED
    if actual_full:
        return O.MISSED_DETECTION
    if sensor_full:
        return O.FALSE_POSITIVE
    return O.NORMAL_OPERATION


def reported_fill(actual_percent, sensor_reading):
    """Fill level the virtual sensor reports to the platform (see module docstring)."""
    if sensor_reading == SensorDetection.FULL:
        return FULL_PERCENT
    ceiling = Decimal(str(get_setting("bin.threshold.full"))) - 1
    return max(Decimal("0"), min(Decimal(str(actual_percent)), ceiling)).quantize(Decimal("0.01"))


def _feed_platform(device, percent):
    """Send one normal telemetry reading for ``device`` through the live ingest pipeline."""
    from .services import ingest_telemetry
    from .simulator import build_payload, solar_voltage_at

    now = timezone.now()
    b = device.bin
    payload = build_payload(
        device, fill=percent, temperature=round(random.uniform(21, 31), 1) if b.waste_type == "PERISHABLE" else None,
        battery=device.battery_percentage if device.battery_percentage is not None else 85,
        solar_voltage=solar_voltage_at(now), timestamp=now,
    )
    payload["firmware_version"] = "virtual-sensor-simulator"
    return ingest_telemetry(payload, source=SensorReading.Source.MANUAL, authenticated_device=device)


def pct_text(percent):
    """60.00 -> '60', 72.50 -> '72.5'."""
    return f"{Decimal(str(percent)).normalize():f}"


def outcome_message(outcome, device, bin_obj, percent):
    d, b, percent = device.device_id, bin_obj.code, pct_text(percent)
    return {
        O.FULL_BIN_DETECTED: f"Bin {b} is full and sensor {d} detected it. Full-bin alert raised.",
        O.MISSED_DETECTION: f"Sensor detection error: bin {b} is full ({percent}%) but sensor {d} reports NOT FULL. Investigate the sensor.",
        O.FALSE_POSITIVE: f"Sensor {d} reports FULL but bin {b} is only {percent}% full (false positive).",
        O.NORMAL_OPERATION: f"Bin {b} is not full ({percent}%) and sensor {d} agrees. Operating normally.",
    }[outcome]


def resolve_percent(actual_fill_percent=None, actual_condition=None):
    """Return the fill percentage from a percentage and/or a condition (they must agree)."""
    if actual_fill_percent is None and not actual_condition:
        raise ValidationError({"actual_fill_percent": "Give the actual fill percentage or the actual bin condition."})
    if actual_fill_percent is None:
        return CONDITION_DEFAULT_PERCENT[actual_condition]
    percent = Decimal(str(actual_fill_percent)).quantize(Decimal("0.01"))
    if not Decimal("0") <= percent <= FULL_PERCENT:
        raise ValidationError({"actual_fill_percent": "Must be between 0 and 100."})
    if actual_condition and condition_for(percent) != actual_condition:
        raise ValidationError({"actual_condition": f"{percent}% does not match '{BinCondition(actual_condition).label}'."})
    return percent


# ------------------------------------------------------------------ querysets
def sensor_candidates(user):
    """All devices of the user's zones attached to an active bin (physical ones are listed but not simulated)."""
    return (scoping.devices(user)
            .filter(is_active=True, bin__isnull=False, bin__is_active=True)
            .select_related("bin__zone", "bin__household", "bin__collection_point", "virtual_state", "virtual_state__last_run"))


def eligible_devices(user):
    return sensor_candidates(user).filter(mode=IoTDevice.Mode.SIMULATED)


def bin_owner(bin_obj):
    if bin_obj.category == "MAIN":
        return bin_obj.collection_point.name if bin_obj.collection_point_id else "Main bin"
    return bin_obj.household.name if bin_obj.household_id else ""


def sensor_dict(device, open_requests=None):
    b = device.bin
    req = (open_requests or {}).get(b.id)
    state = getattr(device, "virtual_state", None)
    percent = state.actual_fill_percent if state else Decimal("0")
    return {
        "id": device.id, "device_id": device.device_id, "name": device.name, "mode": device.mode,
        "eligible": device.mode == IoTDevice.Mode.SIMULATED,
        "connection_status": device.connection_status,
        "zone": b.zone_id, "zone_name": b.zone.name,
        "bin": b.id, "bin_code": b.code, "bin_category": b.category, "waste_type": b.waste_type, "bin_owner": bin_owner(b),
        # live (real pipeline) state, shown for reference only, never changed by a scenario run
        "live_fill_level_percent": str(b.fill_level_percent), "live_bin_status": b.status,
        "live_weight_kg": str(b.current_weight_kg), "max_weight_kg": str(b.max_weight_kg),
        "last_reading_at": b.last_reading_at, "last_collected_at": b.last_collected_at, "last_seen_at": device.last_seen_at,
        "open_request": req,
        # saved scenario configuration and status
        "actual_fill_percent": str(percent), "actual_condition": condition_for(percent),
        "sensor_reading": state.sensor_reading if state else SensorDetection.NOT_FULL,
        "last_outcome": state.last_outcome if state else "",
        "last_simulated_at": state.last_simulated_at if state else None,
        "last_run_code": state.last_run.code if state and state.last_run_id else None,
    }


def overview(user):
    """Zones in the user's scope with their sensors and saved scenario state."""
    from apps.collections.models import CollectionRequest, MainBinCollectionRequest

    open_requests = {r.bin_id: {"id": r.id, "code": r.code, "status": r.status, "kind": "collection"}
                     for r in CollectionRequest.objects.filter(status__in=CollectionRequest.OPEN_STATUSES)}
    open_requests.update({r.main_bin_id: {"id": r.id, "code": r.code, "status": r.status, "kind": "truck"}
                          for r in MainBinCollectionRequest.objects.filter(status__in=MainBinCollectionRequest.OPEN_STATUSES)})
    by_zone = {}
    for device in sensor_candidates(user).order_by("bin__code"):
        by_zone.setdefault(device.bin.zone_id, []).append(sensor_dict(device, open_requests))
    zones = []
    for z in scoping.zones(user).order_by("name"):
        sensors = by_zone.get(z.id, [])
        zones.append({
            "id": z.id, "code": z.code, "name": z.name, "status": z.status,
            "virtual_sensors": sum(1 for s in sensors if s["eligible"]),
            "physical_sensors": sum(1 for s in sensors if not s["eligible"]),
            "sensors": sensors,
        })
    return {"zones": zones, "conditions": [{"value": c.value, "label": c.label} for c in BinCondition],
            "readings": [{"value": r.value, "label": r.label} for r in SensorDetection]}


# ------------------------------------------------------------------ run
def _select_devices(user, scope, zone_ids, configs):
    zones_qs = scoping.zones(user)
    if scope == SimulationRun.Scope.SELECTED_ZONES:
        if not zone_ids:
            raise ValidationError({"zones": "Select at least one zone."})
        zones = list(zones_qs.filter(id__in=zone_ids).order_by("name"))
        missing = set(zone_ids) - {z.id for z in zones}
        if missing:
            raise ValidationError({"zones": f"Unknown zone(s) or outside your zones: {', '.join(map(str, sorted(missing)))}."})
    else:
        zones = list(zones_qs.order_by("name"))
    zone_set = {z.id for z in zones}

    all_devices = {d.id: d for d in sensor_candidates(user).filter(bin__zone_id__in=zone_set)}
    errors = []
    for device_pk in configs:
        d = all_devices.get(device_pk)
        if d is None:
            errors.append(f"Sensor {device_pk} is not an active sensor of the {'selected zones' if scope == SimulationRun.Scope.SELECTED_ZONES else 'your zones'}.")
        elif d.mode != IoTDevice.Mode.SIMULATED:
            errors.append(f"{d.device_id} is a physical sensor; only virtual (simulated) sensors can be used in scenario tests.")
    if errors:
        raise ValidationError({"sensors": errors})

    eligible = [d for d in all_devices.values() if d.mode == IoTDevice.Mode.SIMULATED]
    if scope == SimulationRun.Scope.SELECTED_ZONES and configs:
        eligible = [d for d in eligible if d.id in configs]  # only the sensors that were picked
    if not eligible:
        raise ValidationError({"sensors": "There are no virtual sensors to simulate in the chosen zones. "
                                          "Register a device in Simulation mode for their bins first."})
    eligible.sort(key=lambda d: (d.bin.zone.name, d.bin.code))
    return zones, eligible


def _dedupe_key(outcome, device, since):
    return f"sim:{outcome.lower()}:{device.pk}:{since.isoformat()}"


def run_simulation(user, *, scope, zone_ids=None, sensors=None, trigger=SimulationRun.Trigger.MANUAL, apply_to_platform=True,
                   step=None, follow_level=False):
    """Execute one simulation run.

    ``sensors`` is a list of ``{"device": pk, "actual_fill_percent"?: n, "actual_condition"?: c, "sensor_reading": r}``.
    ALL_ZONES: every eligible sensor runs; entries override its saved configuration.
    SELECTED_ZONES: only the listed sensors run (all sensors of the zones when the list is empty).
    ``step``: raise each sensor's saved level by this many % (continuous simulation). It is applied under the
    sensor's row lock, so a bin emptied by a collector meanwhile (level reset to 0) restarts from 0.
    ``follow_level``: the sensor reading follows the level (FULL at 100 %), i.e. a correctly working sensor.
    """
    configs, picked = {}, set()
    for item in sensors or []:
        picked.add(item["device"])
        if "sensor_reading" in item:  # {"device": pk} alone = run this sensor with its saved / stepped level
            configs[item["device"]] = (
                resolve_percent(item.get("actual_fill_percent"), item.get("actual_condition")), item["sensor_reading"],
            )
    zones, devices = _select_devices(user, scope, list(zone_ids or []), picked)
    now = timezone.now()
    breakdown = {z.id: {"zone": z.id, "zone_name": z.name, "zone_code": z.code, "sensors": 0,
                        **{o: 0 for o in O.values}}
                 for z in zones}

    # Short transactions (one per sensor) so a long run, e.g. a continuous simulation feeding the
    # platform, never keeps the database locked for other users.
    run = SimulationRun.objects.create(scope=scope, trigger=trigger, started_by=user, applied_to_platform=apply_to_platform)
    run.zones.set(zones)
    results = []
    try:
        for device in devices:
            bin_obj = device.bin
            with transaction.atomic():
                state = VirtualSensorState.objects.select_for_update().filter(device=device).first() or VirtualSensorState(device=device)
                percent, reading = configs.get(device.id, (state.actual_fill_percent, state.sensor_reading))
                if step is not None and device.id not in configs:
                    percent = min(FULL_PERCENT, Decimal(str(state.actual_fill_percent)) + Decimal(str(step)))
                percent = Decimal(str(percent)).quantize(Decimal("0.01"))
                if follow_level:
                    reading = SensorDetection.FULL if percent >= FULL_PERCENT else SensorDetection.NOT_FULL
                outcome = classify(percent, reading)
                if outcome != state.last_outcome or state.outcome_since is None:
                    state.outcome_since = now  # condition changed: a new alert episode starts

                status, sent = NS.NONE, 0
                if outcome in {O.FULL_BIN_DETECTED, O.FALSE_POSITIVE}:
                    key = _dedupe_key(outcome, device, state.outcome_since)
                    already = Notification.objects.filter(dedupe_key=key).exists()
                    if outcome == O.FULL_BIN_DETECTED:
                        created = notify.simulation_full_bin(device, bin_obj, run, user, key)
                    else:
                        created = notify.simulation_false_positive(device, bin_obj, pct_text(percent), run, user, key)
                    sent = len(created)
                    status = NS.SENT if sent else (NS.SUPPRESSED if already else NS.NONE)
                state.actual_fill_percent, state.sensor_reading = percent, reading
                state.last_outcome, state.last_simulated_at, state.last_run = outcome, now, run
                state.save()

            result = SimulationResult(
                run=run, zone=bin_obj.zone, bin=bin_obj, device=device, actual_fill_percent=percent,
                actual_condition=condition_for(percent), sensor_reading=reading, outcome=outcome,
                notification_status=status, notifications_created=sent,
                message=outcome_message(outcome, device, bin_obj, percent)[:300],
            )
            if apply_to_platform and _emptied_meanwhile(device, percent):
                apply_to_platform_now = False  # a collector emptied the bin a moment ago: do not report the old level
            else:
                apply_to_platform_now = apply_to_platform
            if apply_to_platform_now:  # ingest_telemetry manages its own transactions
                result.reported_fill_percent = reported_fill(percent, reading)
                ingest = _feed_platform(device, result.reported_fill_percent)
                bin_obj.refresh_from_db()
                result.reading = ingest.reading
                result.reading_disposition = ingest.disposition
                result.bin_status_after = bin_obj.status
                result.collection_request_code = getattr(ingest.collection_request, "code", "") or ""
            results.append(result)
            row = breakdown[bin_obj.zone_id]
            row["sensors"] += 1
            row[outcome.value] += 1
    except Exception:
        run.delete()  # no half-finished run in the history
        raise

    counts = {o: sum(1 for r in results if r.outcome == o) for o in O.values}
    run.zones_simulated = sum(1 for row in breakdown.values() if row["sensors"])
    run.sensors_simulated = len(results)
    run.full_bin_alerts = counts[O.FULL_BIN_DETECTED]
    run.missed_detections = counts[O.MISSED_DETECTION]
    run.false_positives = counts[O.FALSE_POSITIVE]
    run.normal_operations = counts[O.NORMAL_OPERATION]
    run.correct_detections = run.full_bin_alerts + run.normal_operations
    run.notifications_created = sum(r.notifications_created for r in results)
    run.notifications_suppressed = sum(1 for r in results if r.notification_status == NS.SUPPRESSED)
    run.zone_breakdown = list(breakdown.values())
    with transaction.atomic():
        SimulationResult.objects.bulk_create(results)
        run.save()
    audit("iot.scenario_simulation", actor=user, obj=run, changes={
        "scope": scope, "trigger": trigger, "sensors": run.sensors_simulated, "full": run.full_bin_alerts,
        "missed": run.missed_detections, "false_positive": run.false_positives, "normal": run.normal_operations,
        "applied_to_platform": apply_to_platform,
    })
    return run


def _emptied_meanwhile(device, percent):
    """True when the bin was emptied (state reset to 0 by a collection) after this run computed ``percent``."""
    if percent <= 0:
        return False
    current = VirtualSensorState.objects.filter(device=device).values_list("actual_fill_percent", flat=True).first()
    return current is not None and current < percent


def reset(user, zone_ids=None):
    """Forget saved configurations/statuses (sensors become 'untested'); history is kept."""
    active = current_session()
    if active and active.status == SimulationSession.Status.RUNNING:
        raise ValidationError({"non_field_errors": ["Stop the continuous simulation before resetting."]})
    qs = VirtualSensorState.objects.filter(device__in=eligible_devices(user))
    if zone_ids:
        qs = qs.filter(device__bin__zone_id__in=zone_ids)
    count = qs.count()
    qs.delete()
    audit("iot.scenario_simulation_reset", actor=user, changes={"sensors": count, "zones": list(zone_ids or [])})
    return count


# ------------------------------------------------------------------ continuous simulation (server side)
SESSION_INTERVALS = (5, 10, 30, 60)  # seconds
SESSION_DURATIONS = (0, 5, 15, 30, 60, 120)  # minutes, 0 = until stopped
_threads = {}  # session id -> Thread running in this process
RUNNING = SimulationSession.Status.RUNNING


def _error_text(exc):
    if isinstance(exc, ValidationError):
        detail = exc.detail
        if isinstance(detail, dict):
            parts = [v for value in detail.values() for v in (value if isinstance(value, list) else [value])]
        else:
            parts = detail if isinstance(detail, list) else [detail]
        return " ".join(str(p) for p in parts)[:500]
    return str(exc)[:500] or exc.__class__.__name__


def current_session():
    """Latest session. A RUNNING session whose worker stopped (e.g. server restart) is closed here."""
    session = SimulationSession.objects.select_related("started_by", "last_run").first()
    if session is None or session.status != RUNNING:
        return session
    now = timezone.now()
    grace = timedelta(seconds=session.interval_seconds * 3 + 60)
    heartbeat = session.last_cycle_at or session.created_at
    if now - heartbeat > grace:
        expired = session.ends_at is not None and now >= session.ends_at
        SimulationSession.objects.filter(pk=session.pk, status=RUNNING).update(
            status=SimulationSession.Status.COMPLETED if expired else SimulationSession.Status.FAILED,
            stopped_at=now, error="" if expired else "Interrupted: the server stopped while the simulation was running.",
        )
        session.refresh_from_db()
    return session


def session_dict(session):
    if session is None:
        return None
    nxt = None
    if session.status == RUNNING and session.last_cycle_at:
        nxt = session.last_cycle_at + timedelta(seconds=session.interval_seconds)
    return {
        "id": session.id, "status": session.status, "status_label": session.get_status_display(), "scope": session.scope,
        "zone_ids": session.zone_ids, "sensors": len(session.device_ids), "apply_to_platform": session.apply_to_platform,
        "interval_seconds": session.interval_seconds, "fill_step": str(session.fill_step), "duration_minutes": session.duration_minutes,
        "follow_level": session.follow_level,
        "started_by": session.started_by_id, "started_by_name": session.started_by.display_name if session.started_by_id else None,
        "started_at": session.created_at, "ends_at": session.ends_at, "stopped_at": session.stopped_at, "cycles": session.cycles,
        "last_cycle_at": session.last_cycle_at, "next_cycle_at": nxt, "error": session.error,
        "last_run": {"id": session.last_run_id, "code": session.last_run.code} if session.last_run_id else None,
    }


def _empty_start_configs(user, scope, zone_ids, sensors):
    """Sensors restart at 0 % (NOT FULL), except bins still waiting for a collection: they stay full until emptied."""
    from apps.collections.models import CollectionRequest, MainBinCollectionRequest

    devices = eligible_devices(user)
    if scope == SimulationRun.Scope.SELECTED_ZONES:
        devices = devices.filter(bin__zone_id__in=zone_ids or [])
    wanted = {item["device"] for item in sensors or []}
    if wanted:
        devices = devices.filter(id__in=wanted)
    waiting = set(CollectionRequest.objects.filter(status__in=CollectionRequest.OPEN_STATUSES).values_list("bin_id", flat=True))
    waiting |= set(MainBinCollectionRequest.objects.filter(status__in=MainBinCollectionRequest.OPEN_STATUSES).values_list("main_bin_id", flat=True))
    return [{"device": d.id, "actual_fill_percent": FULL_PERCENT if d.bin_id in waiting else Decimal("0"),
             "sensor_reading": SensorDetection.FULL if d.bin_id in waiting else SensorDetection.NOT_FULL} for d in devices]


def start_session(user, *, scope, zone_ids=None, sensors=None, apply_to_platform=True, interval_seconds=5,
                  duration_minutes=15, fill_step=Decimal("0"), follow_level=False, start_from_empty=False):
    """Run the first cycle now (this validates the configuration), then keep running in the background.

    ``start_from_empty`` + ``fill_step`` 10 + ``follow_level``: every sensor reports 0 %, 10 %, 20 % ... 100 %.
    """
    active = current_session()
    if active and active.status == RUNNING:
        who = active.started_by.display_name if active.started_by_id else "another user"
        raise ValidationError({"non_field_errors": [f"A continuous simulation is already running (started by {who}). Stop it first."]})
    if start_from_empty:
        sensors = _empty_start_configs(user, scope, zone_ids, sensors)
    run = run_simulation(user, scope=scope, zone_ids=zone_ids, sensors=sensors, trigger=SimulationRun.Trigger.CONTINUOUS,
                         apply_to_platform=apply_to_platform, follow_level=follow_level)
    now = timezone.now()
    session = SimulationSession.objects.create(
        status=RUNNING, scope=scope,
        zone_ids=[z.id for z in run.zones.all()] if scope == SimulationRun.Scope.SELECTED_ZONES else [],
        device_ids=list(run.results.values_list("device_id", flat=True)), apply_to_platform=apply_to_platform,
        interval_seconds=interval_seconds, fill_step=Decimal(str(fill_step)), duration_minutes=duration_minutes, started_by=user,
        follow_level=follow_level,
        ends_at=now + timedelta(minutes=duration_minutes) if duration_minutes else None, cycles=1, last_cycle_at=now, last_run=run,
    )
    audit("iot.simulation_session_started", actor=user, obj=session, changes={
        "scope": scope, "sensors": len(session.device_ids), "interval_seconds": interval_seconds,
        "duration_minutes": duration_minutes, "fill_step": str(fill_step), "apply_to_platform": apply_to_platform,
        "follow_level": follow_level, "start_from_empty": start_from_empty,
    })
    _spawn(session.pk)
    return session


def stop_session(user):
    session = current_session()
    if session is None or session.status != RUNNING:
        raise ValidationError({"non_field_errors": ["No continuous simulation is running."]})
    if not (user.is_monitor_role or session.started_by_id == user.pk):
        raise PermissionDenied("Only the person who started it or an administrator can stop this simulation.")
    SimulationSession.objects.filter(pk=session.pk, status=RUNNING).update(
        status=SimulationSession.Status.STOPPED, stopped_at=timezone.now(), stopped_by=user,
    )
    audit("iot.simulation_session_stopped", actor=user, obj=session, changes={"cycles": session.cycles})
    session.refresh_from_db()
    return session


def session_cycle(session):
    """One cycle: raise the actual level of the session's sensors by ``fill_step`` and run them."""
    if session.started_by_id is None:
        raise ValidationError({"non_field_errors": ["The user who started the simulation no longer exists."]})
    started = timezone.now()  # the cadence is measured from cycle start to cycle start
    # SELECTED_ZONES runs only listed sensors: list them without values (levels are raised under the row lock)
    sensors = [] if session.scope == SimulationRun.Scope.ALL_ZONES else [{"device": pk} for pk in session.device_ids]
    run = run_simulation(session.started_by, scope=session.scope, zone_ids=session.zone_ids, sensors=sensors,
                         trigger=SimulationRun.Trigger.CONTINUOUS, apply_to_platform=session.apply_to_platform,
                         step=session.fill_step, follow_level=session.follow_level)
    SimulationSession.objects.filter(pk=session.pk).update(cycles=F("cycles") + 1, last_cycle_at=started, last_run=run)
    return run


def _spawn(session_id):
    thread = threading.Thread(target=_session_loop, args=(session_id,), name=f"ecosmart-simulation-{session_id}", daemon=True)
    _threads[session_id] = thread
    thread.start()


def _session_loop(session_id):
    from django.db import connections

    try:
        while True:
            session = SimulationSession.objects.filter(pk=session_id).select_related("started_by").first()
            if session is None or session.status != RUNNING:
                return
            # fixed cadence: a reading every interval_seconds, however long the previous cycle took
            due = (session.last_cycle_at or timezone.now()) + timedelta(seconds=session.interval_seconds)
            time.sleep(max(0.0, (due - timezone.now()).total_seconds()))
            session.refresh_from_db()
            if session.status != RUNNING:
                return
            now = timezone.now()
            if session.ends_at and now >= session.ends_at:
                SimulationSession.objects.filter(pk=session_id, status=RUNNING).update(
                    status=SimulationSession.Status.COMPLETED, stopped_at=now)
                return
            try:
                session_cycle(session)
            except Exception as exc:  # stop cleanly and show the reason on the dashboard
                logger.exception("Continuous simulation %s failed", session_id)
                SimulationSession.objects.filter(pk=session_id, status=RUNNING).update(
                    status=SimulationSession.Status.FAILED, stopped_at=timezone.now(), error=_error_text(exc),
                )
                return
            finally:
                connections.close_all()
    finally:
        _threads.pop(session_id, None)
        connections.close_all()
