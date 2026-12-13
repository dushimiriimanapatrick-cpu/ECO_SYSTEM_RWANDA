"""Automatic workflow steps that otherwise wait for a supervisor (run every minute by the scheduler).

Field actions that need a person on site stay manual (collector accepts / collects / transfers,
driver picks up / delivers). Everything an administrator, zone manager or dispatcher would
otherwise have to do is done here; every step is idempotent and can be switched off in
System settings (category "collections").
"""
import logging
from datetime import timedelta

from django.utils import timezone

from apps.core.models import get_setting
from apps.notifications import services as notify

from . import services as cs
from .models import CollectionRequest

logger = logging.getLogger("ecosmart.automation")
S = CollectionRequest.Status


def assign_pending(zone=None, bins=None):
    """Give unassigned requests to a collector (e.g. a collector was just added to the zone or to the bin)."""
    if not get_setting("collection.auto_assign_collector"):
        return 0
    qs = CollectionRequest.objects.filter(status=S.PENDING, assigned_collector__isnull=True).select_related("zone").order_by("created_at")
    if zone is not None:
        qs = qs.filter(zone=zone)
    if bins is not None:
        qs = qs.filter(bin__in=bins)
    assigned = 0
    for req in qs:
        if cs.auto_assign(req, notify_if_none=False):
            assigned += 1
    return assigned


def handle_unaccepted(now):
    """Remind collectors who have not accepted; after twice the timeout give the task to someone else."""
    timeout = timedelta(minutes=get_setting("collection.accept_timeout_minutes"))
    reassign = get_setting("collection.auto_reassign")
    reminded = reassigned = 0
    stale = (CollectionRequest.objects.filter(status=S.ASSIGNED, assigned_at__lt=now - timeout)
             .select_related("assigned_collector", "household", "zone", "bin"))
    for req in stale:
        previous = req.assigned_collector
        if reassign and req.assigned_at < now - 2 * timeout:
            other, rule = cs.choose_collector(req, exclude={previous.pk} | cs.declined_collector_ids(req))
            if other:
                cs.assign_collector(req, other, actor=None, auto=True, rule=rule)  # marks the old task REASSIGNED
                req.refresh_from_db()
                notify.task_reassigned(req, previous, f"not accepted within {int(2 * timeout.total_seconds() // 60)} min")
                reassigned += 1
                continue
        if notify.accept_reminder(req):  # dedupe: once per request and collector
            reminded += 1
    return reminded, reassigned


def remind_transfers(now):
    hours = get_setting("collection.transfer_reminder_hours")
    count = 0
    for req in CollectionRequest.objects.filter(status=S.COLLECTED, collected_at__lt=now - timedelta(hours=hours)).select_related(
            "assigned_collector", "household"):
        if req.assigned_collector_id and notify.transfer_reminder(req):  # sent once per request
            count += 1
    return count


def auto_complete(now):
    """Transferred requests whose verification reading never came (sensor offline, etc.)."""
    hours = get_setting("collection.auto_complete_hours")
    count = 0
    for req in CollectionRequest.objects.filter(status=S.TRANSFERRED, transferred_at__lt=now - timedelta(hours=hours)):
        cs.complete_request(req, actor=None, system=True)
        count += 1
    return count


def run_automation(now=None):
    now = now or timezone.now()
    summary = {}
    steps = [
        ("auto_assigned", lambda: assign_pending()),
        ("accept_reminders_reassigned", lambda: handle_unaccepted(now)),
        ("transfer_reminders", lambda: remind_transfers(now)),
        ("auto_completed", lambda: auto_complete(now)),
        ("trucks_dispatched", cs.dispatch_waiting_trucks),
    ]
    for name, step in steps:
        try:
            summary[name] = step()
        except Exception:  # one failing step must not stop the others
            logger.exception("Automation step %s failed", name)
    return summary
