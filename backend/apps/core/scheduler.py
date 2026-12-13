"""Built-in scheduler: runs the automatic checks every minute inside the Django server process.

Started from CoreConfig.ready() for ``manage.py runserver`` (only in the serving process, not
the auto-reloader parent), or for any server when ECOSMART_SCHEDULER=1 (e.g. gunicorn).
Disable with ECOSMART_SCHEDULER=0 or the system setting ``automation.scheduler_enabled``.
``manage.py run_periodic_tasks --loop`` and the MQTT listener run the same checks; running
several of them at once is safe because every step is idempotent.
"""
import logging
import os
import sys
import threading
import time

logger = logging.getLogger("ecosmart.scheduler")
INTERVAL_S = int(os.environ.get("ECOSMART_SCHEDULER_INTERVAL", "60"))
_started = False


def should_start():
    flag = os.environ.get("ECOSMART_SCHEDULER", "").strip().lower()
    if flag in {"0", "false", "off", "no"}:
        return False
    if flag in {"1", "true", "on", "yes"}:
        return True
    if len(sys.argv) > 1 and sys.argv[1] == "runserver":
        # with the auto-reloader, Django serves from a child process marked RUN_MAIN=true
        return os.environ.get("RUN_MAIN") == "true" or "--noreload" in sys.argv
    return False


def start():
    global _started
    if _started or not should_start():
        return
    _started = True
    threading.Thread(target=_loop, name="ecosmart-scheduler", daemon=True).start()
    print(f"ECOSMART automation: running automatic checks every {INTERVAL_S} s "
          f"(assignment, reminders, truck dispatch, offline devices, billing).", flush=True)


def _loop():
    from django.db import connections

    from apps.core.models import get_setting
    from apps.core.periodic import run_periodic_checks

    time.sleep(10)  # let the server finish starting
    while True:
        try:
            if get_setting("automation.scheduler_enabled"):
                summary = run_periodic_checks()
                done = {k: v for k, v in summary.items() if v not in (0, (0, 0), None, {}, [])}
                if done:
                    logger.info("Automation: %s", done)
        except Exception:
            logger.exception("Scheduled checks failed")
        finally:
            connections.close_all()
        time.sleep(INTERVAL_S)
