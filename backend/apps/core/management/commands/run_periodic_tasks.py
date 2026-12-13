import time

from django.core.management.base import BaseCommand

from apps.core.periodic import run_periodic_checks


class Command(BaseCommand):
    help = "Detect offline IoT devices and delayed collections. Use --loop for a long-running scheduler."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--interval", type=int, default=60)

    def handle(self, *args, **opts):
        while True:
            summary = run_periodic_checks()
            self.stdout.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {summary}")
            if not opts["loop"]:
                break
            time.sleep(opts["interval"])
