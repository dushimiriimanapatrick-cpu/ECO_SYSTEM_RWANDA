"""Collection request engine (household bins) and truck pickup workflow (main bins).

All state transitions go through this module, inside DB transactions, with row locks
on the bin/request so concurrent sensor messages or double taps cannot create
duplicates or skip states.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.services import audit
from apps.bins import services as bin_services
from apps.bins.models import Bin, BinStatus
from apps.core.exceptions import BusinessRuleError
from apps.core.models import get_setting
from apps.notifications import services as notify

from .models import CollectionRecord, CollectionRequest, CollectionTask, MainBinCollectionRequest, Priority, Trigger

logger = logging.getLogger("ecosmart.collections")
S = CollectionRequest.Status
MS = MainBinCollectionRequest.Status


def _require_status(obj, allowed, action):
    if obj.status not in allowed:
        raise BusinessRuleError(
            f"Cannot {action}: {obj.code} is {obj.get_status_display()}.", code="invalid_transition", status_code=409
        )


# =================================================================== household requests
def ensure_collection_request(bin_obj, reading=None, trigger=Trigger.AUTOMATIC, created_by=None, priority=None, notes=""):
    """Create a collection request for a full household bin unless one is already open.

    Returns the open request (new or existing). Safe against concurrent calls: the bin
    row is locked and a partial unique constraint backs the check.
    """
    if bin_obj.category != Bin.Category.HOUSEHOLD:
        raise BusinessRuleError("Household collection requests are only for household bins.")
    if not bin_obj.is_active or bin_obj.household is None:
        raise BusinessRuleError("Bin is not active or not assigned to a household.")
    try:
        with transaction.atomic():
            locked = Bin.objects.select_for_update().get(pk=bin_obj.pk)
            existing = CollectionRequest.objects.filter(bin=locked, status__in=CollectionRequest.OPEN_STATUSES).first()
            if existing:
                return existing
            hours = get_setting("collection.deadline_hours.household")
            request = CollectionRequest.objects.create(
                bin=locked, household=locked.household, zone=locked.zone, waste_type=locked.waste_type,
                weight_at_request_kg=locked.current_weight_kg, fill_level_at_request=locked.fill_level_percent,
                trigger=trigger, trigger_reading=reading, created_by=created_by,
                priority=priority or (Priority.HIGH if locked.waste_type == "PERISHABLE" else Priority.NORMAL),
                deadline=timezone.now() + timedelta(hours=hours), notes=notes,
            )
            bin_services.set_workflow_status(locked, BinStatus.COLLECTION_REQUESTED)
            audit("collection_request.created", actor=created_by, obj=request,
                  changes={"bin": locked.code, "trigger": trigger, "fill": str(locked.fill_level_percent)})
    except IntegrityError:
        # Another worker created it between our check and insert.
        return CollectionRequest.objects.get(bin=bin_obj, status__in=CollectionRequest.OPEN_STATUSES)

    notify.collection_request_created(request)
    if get_setting("collection.auto_assign_collector"):
        auto_assign(request)
    return request


def pick_collector(zone, exclude=()):
    """Active collector of the zone with the fewest open tasks (``exclude``: user ids to skip)."""
    return (
        zone.active_users("WASTE_COLLECTOR")
        .filter(role=Role.WASTE_COLLECTOR)
        .exclude(pk__in=list(exclude))
        .annotate(open_tasks=Count("assigned_collections", filter=Q(assigned_collections__status__in=CollectionRequest.OPEN_STATUSES)))
        .order_by("open_tasks", "id")
        .first()
    )


def bin_collector(bin_obj, exclude=()):
    """The collector assigned to this bin, if they can take work now."""
    c = bin_obj.assigned_collector if bin_obj.assigned_collector_id else None
    if c is None or c.pk in set(exclude) or not c.is_active or c.role != Role.WASTE_COLLECTOR:
        return None
    if not c.zone_assignments.filter(zone_id=bin_obj.zone_id, is_active=True, assignment_role="WASTE_COLLECTOR").exists():
        return None  # moved to another zone: the zone's collectors take over
    return c


def choose_collector(request, exclude=()):
    """Who gets a collection request, without any admin action:

    1. the collector assigned to the bin (many bins per collector; always a collector of the bin's zone);
    2. otherwise the collector of the bin's zone with the fewest open tasks (collectors can cover several zones);
    3. otherwise nobody: supervisors are asked to assign one, and the request is assigned automatically
       as soon as a collector is added to the bin or the zone.
    Collectors in ``exclude`` (declined / timed out) are skipped.
    Returns ``(collector, rule)`` with rule "bin", "zone" or None.
    """
    collector = bin_collector(request.bin, exclude)
    if collector is not None:
        return collector, "bin"
    collector = pick_collector(request.zone, exclude=exclude)
    return (collector, "zone") if collector is not None else (None, None)


def declined_collector_ids(request):
    """Collectors who declined this request or let it time out: not asked again automatically."""
    return set(request.tasks.filter(status__in=[CollectionTask.Status.DECLINED, CollectionTask.Status.REASSIGNED])
               .values_list("collector_id", flat=True))


def auto_assign(request, exclude=(), notify_if_none=True):
    """Assign the responsible collector (system action, see ``choose_collector``). Returns the collector or None."""
    collector, rule = choose_collector(request, exclude=set(exclude) | declined_collector_ids(request))
    if collector is None:
        if notify_if_none:
            notify.unassigned_request(request)
        return None
    assign_collector(request, collector, actor=None, auto=True, rule=rule)
    return collector


def _lock_request(request):
    return CollectionRequest.objects.select_for_update().select_related("bin", "household", "zone").get(pk=request.pk)


def assign_collector(request, collector, actor=None, auto=False, rule=None):
    if collector.role != Role.WASTE_COLLECTOR or not collector.is_active:
        raise BusinessRuleError("Selected user is not an active waste collector.")
    responsible_for_bin = request.bin.assigned_collector_id == collector.pk
    if not responsible_for_bin and not collector.zone_assignments.filter(
            zone=request.zone, is_active=True, assignment_role="WASTE_COLLECTOR").exists():
        raise BusinessRuleError("Collector is neither assigned to this bin nor to this request's zone.")
    with transaction.atomic():
        req = _lock_request(request)
        _require_status(req, {S.PENDING, S.ASSIGNED, S.ACCEPTED}, "assign")
        if req.assigned_collector_id == collector.pk:
            return req
        req.tasks.filter(status__in=[CollectionTask.Status.ASSIGNED, CollectionTask.Status.ACCEPTED]).update(
            status=CollectionTask.Status.REASSIGNED, responded_at=timezone.now()
        )
        CollectionTask.objects.create(request=req, collector=collector, assigned_by=actor, auto_assigned=auto)
        req.assigned_collector = collector
        req.status = S.ASSIGNED
        req.assigned_at = timezone.now()
        req.accepted_at = None
        req.save()
        bin_services.set_workflow_status(req.bin, BinStatus.COLLECTION_ASSIGNED)
        audit("collection_request.assigned", actor=actor, obj=req,
              changes={"collector": collector.username, "auto": auto, "rule": rule or ("bin" if responsible_for_bin else "zone")})
    notify.collector_assigned(req)
    return req


def _require_collector(req, user):
    if req.assigned_collector_id != user.pk:
        raise BusinessRuleError("This collection task is not assigned to you.", code="forbidden", status_code=403)


def accept_request(request, collector):
    with transaction.atomic():
        req = _lock_request(request)
        _require_collector(req, collector)
        if req.status == S.ACCEPTED:
            return req
        _require_status(req, {S.ASSIGNED}, "accept")
        req.status = S.ACCEPTED
        req.accepted_at = timezone.now()
        req.save()
        req.tasks.filter(collector=collector, status=CollectionTask.Status.ASSIGNED).update(
            status=CollectionTask.Status.ACCEPTED, responded_at=timezone.now()
        )
        audit("collection_request.accepted", actor=collector, obj=req)
    return req


def decline_request(request, collector, reason=""):
    with transaction.atomic():
        req = _lock_request(request)
        _require_collector(req, collector)
        _require_status(req, {S.ASSIGNED}, "decline")
        req.tasks.filter(collector=collector, status=CollectionTask.Status.ASSIGNED).update(
            status=CollectionTask.Status.DECLINED, responded_at=timezone.now()
        )
        req.assigned_collector = None
        req.status = S.PENDING
        req.save()
        bin_services.set_workflow_status(req.bin, BinStatus.COLLECTION_REQUESTED)
        audit("collection_request.declined", actor=collector, obj=req, changes={"reason": reason})
    if get_setting("collection.auto_reassign"):
        other = auto_assign(req, exclude={collector.pk})  # notifies supervisors when nobody is left
        if other:
            req.refresh_from_db()
            notify.task_reassigned(req, collector, "declined" + (f": {reason}" if reason else ""))
    else:
        notify.unassigned_request(req)
    return req


def start_request(request, collector):
    with transaction.atomic():
        req = _lock_request(request)
        _require_collector(req, collector)
        if req.status == S.ON_THE_WAY:
            return req
        _require_status(req, {S.ACCEPTED}, "start")
        req.status = S.ON_THE_WAY
        req.started_at = timezone.now()
        req.save()
    notify.collection_status_changed(req, "Collector on the way", f"The collector is on the way for {req.code}.")
    return req


def confirm_collection(request, collector, weight_kg=None, collected_at=None, client_event_id=None,
                       qr_code=None, notes="", latitude=None, longitude=None):
    """Collector confirms they emptied the household bin. Idempotent on ``client_event_id``."""
    if client_event_id:
        existing = CollectionRecord.objects.filter(client_event_id=client_event_id).select_related("request").first()
        if existing:
            if existing.request_id != request.pk:
                raise BusinessRuleError("client_event_id already used for another request.", code="duplicate_event", status_code=409)
            return existing
    now = timezone.now()
    collected_at = collected_at or now
    if collected_at > now + timedelta(minutes=5):
        raise BusinessRuleError("Collection time cannot be in the future.")
    with transaction.atomic():
        req = _lock_request(request)
        _require_collector(req, collector)
        if hasattr(req, "record"):
            return req.record
        _require_status(req, {S.ACCEPTED, S.ON_THE_WAY}, "confirm collection")
        bin_obj = Bin.objects.select_for_update().get(pk=req.bin_id)
        qr_verified = False
        if qr_code:
            if qr_code.strip() != bin_obj.code:
                raise BusinessRuleError("Scanned QR code does not match this request's bin.", code="qr_mismatch")
            qr_verified = True
        sensor_weight = bin_obj.current_weight_kg
        if weight_kg is not None:
            weight = Decimal(str(weight_kg))
            source = CollectionRecord.WeightSource.MANUAL
        else:
            weight = sensor_weight
            source = CollectionRecord.WeightSource.SENSOR
        if weight < 0:
            raise BusinessRuleError("Collected weight cannot be negative.")
        tolerance = get_setting("bin.weight_tolerance_percent") / Decimal("100")
        if weight > bin_obj.max_weight_kg * tolerance:
            raise BusinessRuleError(
                f"Collected weight {weight} kg exceeds the bin capacity ({bin_obj.max_weight_kg} kg). Check the value."
            )
        record = CollectionRecord.objects.create(
            request=req, bin=bin_obj, household=req.household, zone=req.zone, collector=collector,
            waste_type=req.waste_type, weight_kg=weight, weight_source=source, sensor_weight_kg=sensor_weight,
            fill_level_before=bin_obj.fill_level_percent, collected_at=collected_at, client_event_id=client_event_id,
            qr_verified=qr_verified, notes=notes, latitude=latitude, longitude=longitude,
        )
        req.status = S.COLLECTED
        req.collected_at = collected_at
        req.verification_reading = None
        req.save()
        req.tasks.filter(collector=collector, status__in=[CollectionTask.Status.ACCEPTED, CollectionTask.Status.ASSIGNED]).update(
            status=CollectionTask.Status.DONE, responded_at=now
        )
        # The collector emptied the bin: it is shown EMPTY (0 %) at once so the household can use it again and
        # no new pickup is requested. The next fresh sensor reading still verifies it (verify_after_collection).
        bin_services.mark_emptied(bin_obj, collected_at, now=now)
        audit("collection.confirmed", actor=collector, obj=record,
              changes={"request": req.code, "weight_kg": str(weight), "source": source, "offline_event": bool(client_event_id)})
    notify.collection_status_changed(
        req, "Collection completed", f"Bin {req.bin.code} was collected ({weight} kg). Thank you!", notify.Sev.SUCCESS
    )
    return record


def _unverified_collections(bin_obj):
    return CollectionRequest.objects.filter(bin=bin_obj, status__in=[S.COLLECTED, S.TRANSFERRED], verification_reading__isnull=True)


def has_unverified_collection(bin_obj):
    return _unverified_collections(bin_obj).exists()


def verify_after_collection(bin_obj, reading):
    """Called with the first valid reading after a collection."""
    req = _unverified_collections(bin_obj).order_by("-collected_at").first()
    if req is None:
        return None
    req.verification_reading = reading
    req.save(update_fields=["verification_reading", "updated_at"])
    if reading.derived_status in {BinStatus.FULL, BinStatus.ALMOST_FULL}:
        notify.notify(
            notify._union(notify.monitors(), notify.zone_managers(req.zone)), "Collection verification failed",
            f"{req.code}: bin {bin_obj.code} still reports {reading.fill_level_percent}% after collection.",
            notify.Cat.COLLECTION, notify.Sev.DANGER, f"verify-failed:{req.pk}", related_collection_request=req,
        )
    elif req.status == S.TRANSFERRED:
        complete_request(req, actor=None, system=True)
    return req


def complete_request(request, actor=None, system=False):
    """Close a request. Requires the waste to have been transferred to a main bin (or a supervisor override)."""
    with transaction.atomic():
        req = _lock_request(request)
        if req.status == S.COMPLETED:
            return req
        allowed = {S.TRANSFERRED}
        if actor is not None and actor.role in {Role.SUPER_ADMIN, Role.ADMIN, Role.PLATFORM_STAFF, Role.ZONE_MANAGER}:
            allowed.add(S.COLLECTED)  # supervisor may close without a transfer (e.g. direct-to-truck)
        if not system and actor is not None and actor.role == Role.WASTE_COLLECTOR:
            _require_collector(req, actor)
        _require_status(req, allowed, "complete")
        req.status = S.COMPLETED
        req.completed_at = timezone.now()
        req.save()
        audit("collection_request.completed", actor=actor, obj=req, actor_label="system" if system else None)
    return req


def cancel_request(request, actor, reason):
    if not reason:
        raise BusinessRuleError("A cancellation reason is required.")
    with transaction.atomic():
        req = _lock_request(request)
        _require_status(req, set(CollectionRequest.OPEN_STATUSES), "cancel")
        previous_collector = req.assigned_collector
        req.status = S.CANCELLED
        req.cancelled_at = timezone.now()
        req.status_reason = reason
        req.save()
        req.tasks.filter(status__in=[CollectionTask.Status.ASSIGNED, CollectionTask.Status.ACCEPTED]).update(
            status=CollectionTask.Status.CANCELLED, responded_at=timezone.now()
        )
        bin_services.restore_level_status(req.bin)
        audit("collection_request.cancelled", actor=actor, obj=req, changes={"reason": reason})
    if previous_collector:
        notify.notify(previous_collector, "Collection task cancelled", f"{req.code} was cancelled: {reason}",
                      notify.Cat.COLLECTION, notify.Sev.WARNING, f"collection-cancelled:{req.pk}", related_collection_request=req)
    notify.collection_status_changed(req, "Collection cancelled", f"{req.code} was cancelled: {reason}", notify.Sev.WARNING)
    return req


def fail_request(request, actor, reason):
    if not reason:
        raise BusinessRuleError("A failure reason is required.")
    with transaction.atomic():
        req = _lock_request(request)
        if actor.role == Role.WASTE_COLLECTOR:
            _require_collector(req, actor)
        _require_status(req, {S.ASSIGNED, S.ACCEPTED, S.ON_THE_WAY}, "mark as failed")
        req.status = S.FAILED
        req.status_reason = reason
        req.save()
        bin_services.restore_level_status(req.bin)
        audit("collection_request.failed", actor=actor, obj=req, changes={"reason": reason})
    notify.collection_status_changed(req, "Collection failed", f"{req.code} failed: {reason}", notify.Sev.DANGER)
    # The bin is still full, so a fresh request is raised for follow-up.
    bin_obj = Bin.objects.get(pk=req.bin_id)
    if bin_obj.level_status == BinStatus.FULL:
        ensure_collection_request(bin_obj, trigger=Trigger.MANUAL, created_by=actor, priority=Priority.URGENT,
                                  notes=f"Follow-up of failed {req.code}")
    return req


def set_priority(request, priority, actor):
    if priority not in Priority.values:
        raise BusinessRuleError("Invalid priority.")
    with transaction.atomic():
        req = _lock_request(request)
        _require_status(req, set(CollectionRequest.OPEN_STATUSES), "change priority")
        req.priority = priority
        req.save(update_fields=["priority", "updated_at"])
        audit("collection_request.priority", actor=actor, obj=req, changes={"priority": priority})
    notify.collection_priority_changed(req)
    return req


# =================================================================== main bins / trucks
def _lock_mbr(mbr):
    return MainBinCollectionRequest.objects.select_for_update().select_related("main_bin", "zone").get(pk=mbr.pk)


def ensure_main_bin_request(main_bin, reading=None, trigger=Trigger.AUTOMATIC, requested_by=None):
    if main_bin.category != Bin.Category.MAIN:
        raise BusinessRuleError("Truck requests are only for main collection bins.")
    try:
        with transaction.atomic():
            locked = Bin.objects.select_for_update().get(pk=main_bin.pk)
            existing = MainBinCollectionRequest.objects.filter(main_bin=locked, status__in=MainBinCollectionRequest.OPEN_STATUSES).first()
            if existing:
                return existing
            mbr = MainBinCollectionRequest.objects.create(
                main_bin=locked, zone=locked.zone, waste_type=locked.waste_type, trigger=trigger, requested_by=requested_by,
                weight_at_request_kg=locked.current_weight_kg, fill_level_at_request=locked.fill_level_percent,
                deadline=timezone.now() + timedelta(hours=get_setting("collection.deadline_hours.main_bin")),
            )
            bin_services.set_workflow_status(locked, BinStatus.COLLECTION_REQUESTED)
            audit("main_bin_request.created", actor=requested_by, obj=mbr, changes={"bin": locked.code, "trigger": trigger})
    except IntegrityError:
        return MainBinCollectionRequest.objects.get(main_bin=main_bin, status__in=MainBinCollectionRequest.OPEN_STATUSES)
    notify.main_bin_full(mbr)
    if get_setting("collection.auto_dispatch_trucks") and trigger == Trigger.AUTOMATIC:
        mbr = request_truck(mbr, actor=None, notes="Requested automatically: main bin sensor reports full.")
        mbr = auto_dispatch_truck(mbr)
    return mbr


def pick_vehicle(mbr):
    """Best available truck for a request: active, AVAILABLE, with an active driver and enough free capacity.
    Trucks based in the request's zone first, then the least loaded."""
    from apps.vehicles.models import Vehicle, VehicleAssignment

    weight = mbr.weight_at_request_kg or Decimal("0")
    candidates = []
    for vehicle in Vehicle.objects.filter(is_active=True, status=Vehicle.Status.AVAILABLE):
        assignment = (VehicleAssignment.objects.filter(vehicle=vehicle, is_active=True, driver__is_active=True, driver__role=Role.DRIVER)
                      .select_related("driver").first())
        if assignment is None:
            continue
        load = vehicle_committed_load(vehicle, exclude_pk=mbr.pk)
        if load + weight > vehicle.capacity_kg:
            continue
        candidates.append((vehicle.home_zone_id != mbr.zone_id, load, vehicle.pk, vehicle, assignment.driver))
    if not candidates:
        return None, None
    candidates.sort(key=lambda c: c[:3])
    return candidates[0][3], candidates[0][4]


def auto_dispatch_truck(mbr):
    """System dispatcher: assign truck + driver to a TRUCK_REQUESTED main-bin request."""
    if mbr.status != MS.TRUCK_REQUESTED:
        return mbr
    vehicle, driver = pick_vehicle(mbr)
    if vehicle is None:
        notify.no_truck_available(mbr)
        return mbr
    try:
        return assign_truck(mbr, vehicle, driver, actor=None)
    except BusinessRuleError as exc:  # changed in between (e.g. truck taken): retried by the periodic job
        logger.info("Auto-dispatch of %s postponed: %s", mbr.code, exc)
        return mbr


def dispatch_waiting_trucks():
    """Dispatch every automatic main-bin request still waiting for a truck (oldest first)."""
    if not get_setting("collection.auto_dispatch_trucks"):
        return 0
    count = 0
    for mbr in MainBinCollectionRequest.objects.filter(status=MS.PENDING, trigger=Trigger.AUTOMATIC).order_by("created_at"):
        request_truck(mbr, actor=None, notes="Requested automatically: main bin sensor reports full.")
    for mbr in MainBinCollectionRequest.objects.filter(status=MS.TRUCK_REQUESTED).order_by("truck_requested_at", "created_at"):
        if auto_dispatch_truck(mbr).status == MS.ASSIGNED:
            count += 1
    return count


def request_truck(mbr, actor, notes=""):
    """Ask for a truck: main bin manager / staff, or the system (actor None) when auto-dispatch is enabled."""
    with transaction.atomic():
        req = _lock_mbr(mbr)
        if req.status == MS.TRUCK_REQUESTED:
            return req
        _require_status(req, {MS.PENDING}, "request a truck")
        req.status = MS.TRUCK_REQUESTED
        req.truck_requested_at = timezone.now()
        req.requested_by = actor
        if notes:
            req.notes = notes
        req.save()
        audit("main_bin_request.truck_requested", actor=actor, obj=req)
    notify.truck_requested(req)
    return req


def manual_main_bin_request(main_bin, actor, notes=""):
    """Manager raises a truck request before the sensor threshold (e.g. odour, event)."""
    mbr = ensure_main_bin_request(main_bin, trigger=Trigger.MANUAL, requested_by=actor)
    if mbr.status == MS.PENDING:
        mbr = request_truck(mbr, actor, notes)
    return mbr


def vehicle_committed_load(vehicle, exclude_pk=None):
    qs = MainBinCollectionRequest.objects.filter(vehicle=vehicle, status__in=MainBinCollectionRequest.VEHICLE_LOAD_STATUSES)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.aggregate(total=Sum("weight_at_request_kg"))["total"] or Decimal("0")


def assign_truck(mbr, vehicle, driver, actor):
    from apps.vehicles.models import Vehicle, VehicleAssignment

    if driver.role != Role.DRIVER or not driver.is_active:
        raise BusinessRuleError("Selected user is not an active driver.")
    if not vehicle.is_active or vehicle.status in {Vehicle.Status.MAINTENANCE, Vehicle.Status.UNAVAILABLE}:
        raise BusinessRuleError(f"Vehicle {vehicle.registration_number} is not available ({vehicle.get_status_display()}).")
    if not VehicleAssignment.objects.filter(vehicle=vehicle, driver=driver, is_active=True).exists():
        raise BusinessRuleError("Driver is not currently assigned to this vehicle.")
    with transaction.atomic():
        req = _lock_mbr(mbr)
        _require_status(req, {MS.TRUCK_REQUESTED, MS.ASSIGNED}, "assign a truck")
        load = vehicle_committed_load(vehicle, exclude_pk=req.pk) + (req.weight_at_request_kg or Decimal("0"))
        if load > vehicle.capacity_kg:
            raise BusinessRuleError(
                f"Assignment exceeds vehicle capacity: {load} kg committed vs {vehicle.capacity_kg} kg capacity.",
                code="capacity_exceeded",
            )
        req.vehicle = vehicle
        req.driver = driver
        req.assigned_by = actor
        req.assigned_at = timezone.now()
        req.status = MS.ASSIGNED
        req.save()
        Vehicle.objects.filter(pk=vehicle.pk, status=Vehicle.Status.AVAILABLE).update(status=Vehicle.Status.ASSIGNED)
        bin_services.set_workflow_status(req.main_bin, BinStatus.COLLECTION_ASSIGNED)
        audit("main_bin_request.assigned", actor=actor, obj=req, changes={"vehicle": vehicle.registration_number, "driver": driver.username})
    notify.truck_assigned(req)
    return req


def _require_driver(req, user):
    if req.driver_id != user.pk:
        raise BusinessRuleError("This truck assignment is not yours.", code="forbidden", status_code=403)


def driver_accept(mbr, driver):
    with transaction.atomic():
        req = _lock_mbr(mbr)
        _require_driver(req, driver)
        if req.status == MS.ACCEPTED:
            return req
        _require_status(req, {MS.ASSIGNED}, "accept")
        req.status = MS.ACCEPTED
        req.accepted_at = timezone.now()
        req.save()
        audit("main_bin_request.accepted", actor=driver, obj=req)
    notify.truck_status_changed(req, "Driver accepted", f"{driver.display_name} accepted {req.code}.")
    return req


def driver_depart(mbr, driver):
    from apps.vehicles.models import Vehicle

    with transaction.atomic():
        req = _lock_mbr(mbr)
        _require_driver(req, driver)
        if req.status == MS.ON_ROUTE:
            return req
        _require_status(req, {MS.ACCEPTED}, "start the trip")
        req.status = MS.ON_ROUTE
        req.departed_at = timezone.now()
        req.save()
        Vehicle.objects.filter(pk=req.vehicle_id).update(status=Vehicle.Status.ON_ROUTE)
    notify.truck_status_changed(req, "Truck on route", f"{req.vehicle.registration_number} is on the way to {req.main_bin.code}.")
    return req


def confirm_pickup(mbr, driver, pickup_weight_kg=None, picked_up_at=None, client_event_id=None, notes=""):
    from apps.transfers.models import WasteTransfer
    from apps.vehicles.models import Vehicle

    if client_event_id:
        existing = MainBinCollectionRequest.objects.filter(client_event_id=client_event_id).first()
        if existing:
            if existing.pk != mbr.pk:
                raise BusinessRuleError("client_event_id already used.", code="duplicate_event", status_code=409)
            return existing
    with transaction.atomic():
        req = _lock_mbr(mbr)
        _require_driver(req, driver)
        if req.status == MS.PICKED_UP:
            return req
        _require_status(req, {MS.ACCEPTED, MS.ON_ROUTE}, "confirm pickup")
        main_bin = Bin.objects.select_for_update().get(pk=req.main_bin_id)
        weight = Decimal(str(pickup_weight_kg)) if pickup_weight_kg is not None else main_bin.current_weight_kg
        if weight < 0:
            raise BusinessRuleError("Pickup weight cannot be negative.")
        if weight > req.vehicle.capacity_kg:
            raise BusinessRuleError(f"Pickup weight {weight} kg exceeds vehicle capacity {req.vehicle.capacity_kg} kg.")
        now = timezone.now()
        req.status = MS.PICKED_UP
        req.picked_up_at = picked_up_at or now
        req.pickup_weight_kg = weight
        req.client_event_id = client_event_id
        if notes:
            req.notes = (req.notes + "\n" + notes).strip()
        req.save()
        # Attach the transfers this pickup removed, then reset the main-bin ledger.
        WasteTransfer.objects.filter(destination_main_bin=main_bin, truck_request__isnull=True).update(truck_request=req)
        main_bin.ledger_weight_kg = Decimal("0")
        main_bin.save(update_fields=["ledger_weight_kg", "updated_at"])
        bin_services.mark_emptied(main_bin, req.picked_up_at, now=now)  # the truck emptied it: 0 % until the next reading
        Vehicle.objects.filter(pk=req.vehicle_id).update(status=Vehicle.Status.COLLECTING)
        audit("main_bin_request.picked_up", actor=driver, obj=req, changes={"weight_kg": str(weight)})
    notify.truck_status_changed(req, "Main bin picked up", f"{req.code}: {weight} kg picked up from {req.main_bin.code}.", notify.Sev.SUCCESS)
    return req


def confirm_delivery(mbr, driver, destination, delivered_weight_kg=None, delivered_at=None):
    from apps.vehicles.models import Vehicle

    if not destination.is_active or not destination.accepts(mbr.waste_type):
        raise BusinessRuleError(f"{destination.name} does not accept {mbr.get_waste_type_display().lower()} waste.")
    with transaction.atomic():
        req = _lock_mbr(mbr)
        _require_driver(req, driver)
        if req.status in {MS.DELIVERED, MS.COMPLETED}:
            return req
        _require_status(req, {MS.PICKED_UP}, "confirm delivery")
        weight = Decimal(str(delivered_weight_kg)) if delivered_weight_kg is not None else req.pickup_weight_kg
        req.destination = destination
        req.delivered_at = delivered_at or timezone.now()
        req.delivered_weight_kg = weight
        req.status = MS.COMPLETED
        req.completed_at = timezone.now()
        req.save()
        if not MainBinCollectionRequest.objects.filter(vehicle=req.vehicle, status__in=MainBinCollectionRequest.VEHICLE_LOAD_STATUSES).exists():
            Vehicle.objects.filter(pk=req.vehicle_id).update(status=Vehicle.Status.AVAILABLE)
        audit("main_bin_request.delivered", actor=driver, obj=req, changes={"destination": destination.name, "weight_kg": str(weight)})
    notify.truck_status_changed(req, "Delivery confirmed", f"{req.code}: {weight} kg delivered to {destination.name}.", notify.Sev.SUCCESS)
    dispatch_waiting_trucks()  # the truck is free again: serve bins that were waiting
    return req


def cancel_main_bin_request(mbr, actor, reason):
    from apps.vehicles.models import Vehicle

    if not reason:
        raise BusinessRuleError("A cancellation reason is required.")
    with transaction.atomic():
        req = _lock_mbr(mbr)
        _require_status(req, set(MainBinCollectionRequest.OPEN_STATUSES), "cancel")
        req.status = MS.CANCELLED
        req.status_reason = reason
        req.save()
        if req.vehicle_id and not MainBinCollectionRequest.objects.filter(
            vehicle=req.vehicle, status__in=MainBinCollectionRequest.VEHICLE_LOAD_STATUSES
        ).exists():
            Vehicle.objects.filter(pk=req.vehicle_id).update(status=Vehicle.Status.AVAILABLE)
        bin_services.restore_level_status(req.main_bin)
        audit("main_bin_request.cancelled", actor=actor, obj=req, changes={"reason": reason})
    notify.truck_status_changed(req, "Truck collection cancelled", f"{req.code} was cancelled: {reason}", notify.Sev.WARNING, include_driver=True)
    return req


# =================================================================== periodic checks
def flag_delayed_requests(now=None):
    now = now or timezone.now()
    count = 0
    escalate = get_setting("collection.escalate_delayed")
    for req in CollectionRequest.objects.filter(status__in=CollectionRequest.OPEN_STATUSES, is_delayed=False, deadline__lt=now):
        req.is_delayed = True
        fields = ["is_delayed", "updated_at"]
        if escalate and req.priority != Priority.URGENT:
            req.priority = Priority.URGENT
            fields.append("priority")
        req.save(update_fields=fields)
        notify.delayed_collection(req)
        if "priority" in fields:
            audit("collection_request.priority", obj=req, changes={"priority": Priority.URGENT, "reason": "deadline passed"}, actor_label="system")
            notify.collection_priority_changed(req)
        count += 1
    for mbr in MainBinCollectionRequest.objects.filter(status__in=MainBinCollectionRequest.OPEN_STATUSES, is_delayed=False, deadline__lt=now):
        mbr.is_delayed = True
        mbr.save(update_fields=["is_delayed", "updated_at"])
        notify.delayed_truck_request(mbr)
        count += 1
    return count
