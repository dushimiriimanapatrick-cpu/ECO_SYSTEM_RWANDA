"""In-app notifications (always) + FCM push and e-mail (when configured).

Every notification carries a ``dedupe_key`` that identifies the *event instance*
(e.g. "bin 12 almost full since its last collection"). A recipient never gets two
notifications with the same key, so repeated sensor readings do not spam users.
"""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Q

from apps.accounts.models import MONITOR_ROLES, Role, User
from apps.core.models import get_setting

from . import fcm
from .models import Notification

logger = logging.getLogger("ecosmart.notifications")
Cat = Notification.Category
Sev = Notification.Severity


# ------------------------------------------------------------------ recipients
def monitors():
    return User.objects.filter(is_active=True, role__in=MONITOR_ROLES)


def zone_staff(zone, assignment_role):
    if zone is None:
        return User.objects.none()
    return zone.active_users(assignment_role)


def zone_managers(zone):
    return zone_staff(zone, "ZONE_MANAGER")


def zone_collectors(zone):
    return zone_staff(zone, "WASTE_COLLECTOR")


def main_bin_managers(main_bin):
    point = main_bin.collection_point
    ids = set(zone_staff(main_bin.zone, "MAIN_BIN_MANAGER").values_list("id", flat=True))
    if point and point.manager_id and point.manager.is_active:
        ids.add(point.manager_id)
    return User.objects.filter(id__in=ids)


def household_users(household):
    if household is None:
        return User.objects.none()
    return User.objects.filter(
        is_active=True, household_memberships__household=household, household_memberships__is_active=True
    ).distinct()


def _union(*querysets):
    ids = set()
    for qs in querysets:
        if qs is None:
            continue
        if isinstance(qs, User):
            ids.add(qs.pk)
        else:
            ids.update(qs.values_list("id", flat=True))
    return User.objects.filter(id__in=ids, is_active=True)


# ------------------------------------------------------------------ core
def notify(recipients, title, message, category, severity=Sev.INFO, dedupe_key="", **related):
    """Create notifications for each recipient; returns the list actually created."""
    if isinstance(recipients, User):
        recipients = [recipients]
    created = []
    for user in recipients:
        if dedupe_key and Notification.objects.filter(recipient=user, dedupe_key=dedupe_key).exists():
            continue
        notification = Notification.objects.create(
            recipient=user, title=title[:150], message=message, category=category,
            severity=severity, dedupe_key=dedupe_key[:150], **related,
        )
        _deliver_external(notification)
        created.append(notification)
    return created


def _deliver_external(notification):
    user = notification.recipient
    profile = getattr(user, "profile", None)
    fields = []
    if get_setting("notifications.push_enabled") and (profile is None or profile.receive_push_notifications):
        notification.push_status = fcm.send_to_user(user, notification)
        fields.append("push_status")
    email_on = settings.EMAIL_NOTIFICATIONS_ENABLED and get_setting("notifications.email_enabled")
    if email_on and user.email and notification.severity in {Sev.WARNING, Sev.DANGER} and (profile is None or profile.receive_email_notifications):
        try:
            send_mail(f"[ECOSMART] {notification.title}", notification.message, None, [user.email], fail_silently=False)
            notification.email_status = "SENT"
        except Exception as exc:  # pragma: no cover - depends on SMTP
            logger.warning("E-mail notification failed for %s: %s", user, exc)
            notification.email_status = "FAILED"
        fields.append("email_status")
    if fields:
        notification.save(update_fields=fields)


def mark_read(notification):
    from django.utils import timezone

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at"])


def unread_count(user):
    return Notification.objects.filter(recipient=user, is_read=False).count()


# ------------------------------------------------------------------ event helpers
def _cycle(bin_obj):
    return bin_obj.last_collected_at.isoformat() if bin_obj.last_collected_at else "initial"


def bin_almost_full(bin_obj):
    key = f"bin-almost-full:{bin_obj.pk}:{_cycle(bin_obj)}"
    msg = f"Bin {bin_obj.code} ({bin_obj.get_waste_type_display()}) is {bin_obj.fill_level_percent}% full."
    if bin_obj.category == "HOUSEHOLD":
        recipients = household_users(bin_obj.household)
    else:
        recipients = _union(main_bin_managers(bin_obj), zone_managers(bin_obj.zone), monitors())
    return notify(recipients, "Bin almost full", msg, Cat.BIN_ALERT, Sev.WARNING, key, related_bin=bin_obj)


def collection_request_created(request):
    bin_obj = request.bin
    key = f"collection-created:{request.pk}"
    notify(
        household_users(request.household), "Collection requested",
        f"Your {bin_obj.get_waste_type_display().lower()} bin {bin_obj.code} is full. A collection has been requested ({request.code}).",
        Cat.COLLECTION, Sev.INFO, key, related_bin=bin_obj, related_collection_request=request,
    )
    notify(
        _union(monitors(), zone_managers(request.zone)), "New collection request",
        f"{request.code}: bin {bin_obj.code} at {request.household.name} is full ({request.fill_level_at_request}%).",
        Cat.COLLECTION, Sev.WARNING, key, related_bin=bin_obj, related_collection_request=request,
    )


def collector_assigned(request):
    collector = request.assigned_collector
    key = f"collection-assigned:{request.pk}:{collector.pk}"
    notify(
        collector, "New collection assignment",
        f"{request.code}: collect {request.bin.get_waste_type_display().lower()} waste at {request.household.name} "
        f"({request.household.address_line or request.zone.name}). Priority: {request.get_priority_display()}.",
        Cat.COLLECTION, Sev.WARNING, key, related_bin=request.bin, related_collection_request=request,
    )
    notify(
        household_users(request.household), "Collector assigned",
        f"{collector.display_name} has been assigned to collect bin {request.bin.code}.",
        Cat.COLLECTION, Sev.INFO, key, related_collection_request=request,
    )


def accept_reminder(request):
    """Collector has not accepted an automatically assigned task yet."""
    collector = request.assigned_collector
    return notify(
        collector, "Reminder: please accept your collection task",
        f"{request.code}: the {request.bin.get_waste_type_display().lower()} bin at {request.household.name} "
        f"({request.household.address_line or request.zone.name}) is full and waiting for you. Accept it in the app, "
        f"or it will be given to another collector.",
        Cat.COLLECTION, Sev.WARNING, f"accept-reminder:{request.pk}:{collector.pk}", related_collection_request=request,
    )


def task_reassigned(request, previous_collector, reason):
    notify(
        previous_collector, "Collection task re-assigned",
        f"{request.code} was given to another collector ({reason}). You do not need to go.",
        Cat.COLLECTION, Sev.INFO, f"task-reassigned:{request.pk}:{previous_collector.pk}", related_collection_request=request,
    )
    notify(
        _union(monitors(), zone_managers(request.zone)), "Collection re-assigned automatically",
        f"{request.code}: {previous_collector.display_name} → {request.assigned_collector.display_name} ({reason}).",
        Cat.COLLECTION, Sev.INFO, f"task-reassigned:{request.pk}:{previous_collector.pk}", related_collection_request=request,
    )


def transfer_reminder(request):
    return notify(
        request.assigned_collector, "Reminder: transfer the collected waste",
        f"{request.code}: waste collected at {request.household.name} has not been transferred to a main bin yet. "
        f"Record the transfer in the app when you empty it into a main bin.",
        Cat.TRANSFER, Sev.WARNING, f"transfer-reminder:{request.pk}", related_collection_request=request,
    )


def no_truck_available(mbr):
    notify(
        _union(monitors(), main_bin_managers(mbr.main_bin), zone_managers(mbr.zone)), "No truck available",
        f"{mbr.code}: main bin {mbr.main_bin.code} is full but no truck with a driver and enough capacity is available. "
        f"It will be dispatched automatically as soon as one is free.",
        Cat.TRUCK, Sev.DANGER, f"no-truck:{mbr.pk}", related_main_bin_request=mbr,
    )


def unassigned_request(request):
    notify(
        _union(monitors(), zone_managers(request.zone)), "Collection request needs a collector",
        f"{request.code}: bin {request.bin.code} in {request.zone.name} is full but no collector is responsible for it "
        f"(none assigned to the bin and none available in the zone). Assign a collector to the bin or to the zone: "
        f"the request is then assigned and the collector notified automatically. You can also assign one to this request now.",
        Cat.COLLECTION, Sev.DANGER, f"collection-unassigned:{request.pk}", related_collection_request=request,
    )


def collection_status_changed(request, title, message, severity=Sev.INFO, include_household=True, include_collector=False):
    key = f"collection-status:{request.pk}:{request.status}"
    recipients = [_union(monitors(), zone_managers(request.zone))]
    if include_household:
        recipients.append(household_users(request.household))
    if include_collector and request.assigned_collector_id:
        recipients.append(request.assigned_collector)
    notify(_union(*recipients), title, message, Cat.COLLECTION, severity, key, related_collection_request=request, related_bin=request.bin)


def collection_priority_changed(request):
    if request.assigned_collector_id:
        notify(
            request.assigned_collector, "Collection priority changed",
            f"{request.code} priority is now {request.get_priority_display()}.",
            Cat.COLLECTION, Sev.WARNING, f"collection-priority:{request.pk}:{request.priority}",
            related_collection_request=request,
        )


def transfer_recorded(transfer):
    notify(
        transfer.collector, "Transfer confirmed",
        f"{transfer.code}: {transfer.weight_kg} kg transferred to main bin {transfer.destination_main_bin.code}.",
        Cat.TRANSFER, Sev.SUCCESS, f"transfer:{transfer.pk}",
    )


def main_bin_full(mbr):
    main_bin = mbr.main_bin
    key = f"main-bin-full:{mbr.pk}"
    notify(
        _union(main_bin_managers(main_bin), zone_managers(main_bin.zone), monitors()), "Main bin full",
        f"Main bin {main_bin.code} at {main_bin.collection_point} is full ({mbr.fill_level_at_request or main_bin.weight_utilization_percent}%). "
        f"Request {mbr.code} is waiting for a truck request.",
        Cat.MAIN_BIN, Sev.DANGER, key, related_bin=main_bin, related_main_bin_request=mbr,
    )


def truck_requested(mbr):
    notify(
        _union(monitors(), zone_managers(mbr.zone)), "Truck collection requested",
        f"{mbr.code}: a truck is requested for main bin {mbr.main_bin.code} ({mbr.zone.name}).",
        Cat.TRUCK, Sev.WARNING, f"truck-requested:{mbr.pk}", related_main_bin_request=mbr,
    )


def truck_assigned(mbr):
    key = f"truck-assigned:{mbr.pk}:{mbr.driver_id}"
    notify(
        mbr.driver, "New truck assignment",
        f"{mbr.code}: pick up main bin {mbr.main_bin.code} at {mbr.main_bin.collection_point} with {mbr.vehicle.registration_number}.",
        Cat.TRUCK, Sev.WARNING, key, related_main_bin_request=mbr,
    )
    notify(
        main_bin_managers(mbr.main_bin), "Truck assigned",
        f"{mbr.vehicle.registration_number} ({mbr.driver.display_name}) is assigned to {mbr.code}.",
        Cat.TRUCK, Sev.INFO, key, related_main_bin_request=mbr,
    )


def truck_status_changed(mbr, title, message, severity=Sev.INFO, include_driver=False):
    recipients = [main_bin_managers(mbr.main_bin), monitors(), zone_managers(mbr.zone)]
    if include_driver and mbr.driver_id:
        recipients.append(mbr.driver)
    notify(_union(*recipients), title, message, Cat.TRUCK, severity, f"truck-status:{mbr.pk}:{mbr.status}", related_main_bin_request=mbr)


def device_offline(device):
    zone = device.zone
    notify(
        _union(monitors(), zone_managers(zone)), "IoT device offline",
        f"Device {device.device_id} (bin {device.bin.code if device.bin_id else '-'}) has not reported since "
        f"{device.last_seen_at:%Y-%m-%d %H:%M}.",
        Cat.DEVICE, Sev.DANGER, f"device-offline:{device.pk}:{device.last_seen_at.isoformat() if device.last_seen_at else 'never'}",
        related_device=device, related_bin=device.bin,
    )


def abnormal_reading(device, issues, day_key):
    notify(
        _union(monitors(), zone_managers(device.zone)), "Abnormal sensor reading",
        f"Device {device.device_id}: {', '.join(issues)}.",
        Cat.DEVICE, Sev.WARNING, f"abnormal:{device.pk}:{'-'.join(sorted(issues))}:{day_key}",
        related_device=device, related_bin=device.bin,
    )


def device_alert(device, alert, detail, day_key):
    notify(
        _union(monitors(), zone_managers(device.zone)), f"Device alert: {alert}",
        f"Device {device.device_id} reported {alert}. {detail}".strip(),
        Cat.DEVICE, Sev.WARNING, f"device-alert:{device.pk}:{alert}:{day_key}", related_device=device, related_bin=device.bin,
    )


def delayed_collection(request):
    collector = [request.assigned_collector] if request.assigned_collector_id else []
    notify(
        _union(monitors(), zone_managers(request.zone), *collector), "Delayed collection",
        f"{request.code} passed its deadline ({request.deadline:%Y-%m-%d %H:%M}) and is still {request.get_status_display()}.",
        Cat.COLLECTION, Sev.DANGER, f"collection-delayed:{request.pk}", related_collection_request=request,
    )


def delayed_truck_request(mbr):
    notify(
        _union(monitors(), zone_managers(mbr.zone), main_bin_managers(mbr.main_bin)), "Delayed truck collection",
        f"{mbr.code} passed its deadline and is still {mbr.get_status_display()}.",
        Cat.TRUCK, Sev.DANGER, f"truck-delayed:{mbr.pk}", related_main_bin_request=mbr,
    )


def schedule_changed(schedule):
    from apps.households.models import Household

    households = Household.objects.filter(zone=schedule.zone, status="ACTIVE")
    users = User.objects.filter(
        is_active=True, household_memberships__household__in=households, household_memberships__is_active=True
    ).distinct()
    notify(
        users, "Collection schedule changed",
        f"{schedule.get_weekday_display()} {schedule.start_time:%H:%M}-{schedule.end_time:%H:%M}: "
        f"{schedule.get_waste_type_display()} collection in {schedule.zone.name}.",
        Cat.SCHEDULE, Sev.INFO, f"schedule:{schedule.pk}:{schedule.updated_at.isoformat()}",
    )


def complaint_submitted(complaint):
    zone_mgrs = zone_managers(complaint.zone) if complaint.zone_id else User.objects.none()
    notify(
        _union(monitors().filter(~Q(role=Role.SUPER_ADMIN)), zone_mgrs), "New service request",
        f"{complaint.code}: {complaint.subject}", Cat.COMPLAINT, Sev.INFO, f"complaint:{complaint.pk}",
    )


# ------------------------------------------------------------------ virtual sensor scenario simulator
SIMULATION_TITLE_PREFIX = "[Simulation] "


def _simulation_recipients(zone, actor, include_collectors):
    groups = [monitors(), zone_managers(zone), actor]
    if include_collectors:
        groups.append(zone_collectors(zone))
    return _union(*groups)


def simulation_full_bin(device, bin_obj, run, actor, dedupe_key):
    """Scenario 1: bin is full and the virtual sensor detected it."""
    return notify(
        _simulation_recipients(bin_obj.zone, actor, include_collectors=True), SIMULATION_TITLE_PREFIX + "Full bin detected",
        f"Virtual sensor {device.device_id} reports bin {bin_obj.code} in {bin_obj.zone.name} as FULL. "
        f"Simulation {run.code}; test data, no collection request was created.",
        Cat.BIN_ALERT, Sev.DANGER, dedupe_key, related_bin=bin_obj, related_device=device,
    )


def simulation_false_positive(device, bin_obj, actual_fill, run, actor, dedupe_key):
    """Scenario 3: the virtual sensor reports FULL although the bin is not full."""
    return notify(
        _simulation_recipients(bin_obj.zone, actor, include_collectors=False), SIMULATION_TITLE_PREFIX + "Sensor false positive",
        f"Virtual sensor {device.device_id} reports bin {bin_obj.code} in {bin_obj.zone.name} as FULL, "
        f"but the bin is only {actual_fill}% full. Check the sensor. Simulation {run.code}.",
        Cat.DEVICE, Sev.WARNING, dedupe_key, related_bin=bin_obj, related_device=device,
    )


# ------------------------------------------------------------------ household self-registration
def household_registration_submitted(reg):
    zone = f" in {reg.zone.name}" if reg.zone_id else " (zone not known yet)"
    where = reg.address_line or ("GPS location given" if reg.latitude is not None else "no address given")
    return notify(
        _union(monitors(), zone_managers(reg.zone) if reg.zone_id else None), "New household registration",
        f"{reg.household_name} ({reg.representative_name or reg.user.username}, {reg.contact_number or 'no phone'}){zone}: {where}. "
        f"Approve it in Registry → Household registrations to create the household and its bins.",
        Cat.SYSTEM, Sev.WARNING, f"registration:{reg.pk}:{reg.submitted_at.isoformat() if reg.submitted_at else 'new'}",
    )


def household_registration_approved(reg, household, bins, collector=None):
    codes = ", ".join(b.code for b in bins) or "none yet"
    who = (f"{collector.display_name} is your waste collector." if collector
           else "A waste collector of your zone is sent automatically when a bin is full.")
    return notify(
        reg.user, "Your household is registered",
        f"{household.name} ({household.code}) is approved in {household.zone.name}. Your bins: {codes}. {who}",
        Cat.SYSTEM, Sev.SUCCESS, f"registration-approved:{reg.pk}",
    )


def household_auto_registered(reg, household, bins):
    """Staff info: a household signed up and got its bins automatically (nothing to approve)."""
    codes = ", ".join(b.code for b in bins) or "none"
    return notify(
        _union(monitors(), zone_managers(household.zone)), "New household registered",
        f"{household.name} ({household.code}, {reg.contact_number or 'no phone'}) signed up in {household.zone.name}. "
        f"Bins issued automatically: {codes}.",
        Cat.SYSTEM, Sev.INFO, f"registration-auto:{reg.pk}",
    )


def household_registration_rejected(reg):
    return notify(
        reg.user, "Household registration needs changes",
        f"Your registration was not approved: {reg.rejection_reason}. Correct your details in the app and send it again.",
        Cat.SYSTEM, Sev.WARNING, f"registration-rejected:{reg.pk}:{reg.reviewed_at.isoformat() if reg.reviewed_at else ''}",
    )
