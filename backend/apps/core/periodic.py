"""Periodic operational checks (run by run_periodic_tasks or inside the MQTT listener)."""
import logging

from django.db import close_old_connections

logger = logging.getLogger("ecosmart.periodic")


def run_periodic_checks():
    from apps.collections.services import flag_delayed_requests
    from apps.iot.services import check_heartbeats

    close_old_connections()
    summary = {"devices_marked_offline": 0, "delayed_requests": 0}
    try:
        summary["devices_marked_offline"] = len(check_heartbeats())
    except Exception:
        logger.exception("Heartbeat check failed")
    try:
        summary["delayed_requests"] = flag_delayed_requests()
    except Exception:
        logger.exception("Delayed-request check failed")
    try:
        from apps.collections.automation import run_automation

        summary.update(run_automation())
    except Exception:
        logger.exception("Workflow automation failed")
    try:
        summary.update(_billing_hourly())
    except Exception:
        logger.exception("Billing run failed")
    return summary


def _billing_hourly():
    """Issue bills / send payment reminders at most once an hour (the loop runs every minute)."""
    from django.core.cache import cache

    from apps.billing.services import run_billing

    if not cache.add("ecosmart:billing:last-run", 1, 3600):
        return {}
    return run_billing()
