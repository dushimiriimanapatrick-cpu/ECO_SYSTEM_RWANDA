import signal
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.core.periodic import run_periodic_checks
from apps.iot.mqtt.client import MqttListener, subscription_topics


class Command(BaseCommand):
    help = "Run the MQTT ingestion service (subscribes to device topics and processes telemetry)."

    def add_arguments(self, parser):
        parser.add_argument("--workers", type=int, default=2)
        parser.add_argument("--periodic-interval", type=int, default=30,
                            help="Seconds between heartbeat/delay checks (0 disables; use run_periodic_tasks instead)")
        parser.add_argument("--run-seconds", type=int, default=0, help="Stop after N seconds (testing)")

    def handle(self, *args, **opts):
        cfg = settings.MQTT
        self.stdout.write(f"MQTT broker {cfg['HOST']}:{cfg['PORT']} tls={cfg['USE_TLS']} topics={subscription_topics()}")
        listener = MqttListener(workers=opts["workers"])
        stop = {"flag": False}

        def _signal(*_):
            stop["flag"] = True

        signal.signal(signal.SIGINT, _signal)
        signal.signal(signal.SIGTERM, _signal)
        listener.start()
        started = time.time()
        last_periodic = 0
        try:
            while not stop["flag"]:
                if opts["periodic_interval"] and time.time() - last_periodic >= opts["periodic_interval"]:
                    summary = run_periodic_checks()
                    if any(summary.values()):
                        self.stdout.write(f"periodic: {summary}")
                    last_periodic = time.time()
                if opts["run_seconds"] and time.time() - started >= opts["run_seconds"]:
                    break
                time.sleep(0.5)
        finally:
            listener.stop()
            self.stdout.write(f"MQTT listener stopped. stats={listener.stats}")
