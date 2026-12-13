"""Give every active bin that has no IoT device a virtual (simulated) sensor, so it can be simulated.

    python manage.py ensure_virtual_sensors            # all bins without a device
    python manage.py ensure_virtual_sensors --dry-run  # only list them
"""
from django.core.management.base import BaseCommand

from apps.bins.models import Bin
from apps.iot.services import ensure_virtual_sensor


class Command(BaseCommand):
    help = "Create virtual sensors for active bins without any IoT device"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **opts):
        bins = Bin.objects.filter(is_active=True, iot_device__isnull=True).select_related("zone").order_by("code")
        if opts["dry_run"]:
            for b in bins:
                self.stdout.write(f"{b.code} ({b.zone.name}) has no device")
            self.stdout.write(f"{bins.count()} bin(s) without a device")
            return
        created = [d for d in (ensure_virtual_sensor(b) for b in bins) if d]
        for d in created:
            self.stdout.write(f"{d.device_id} -> {d.bin.code}")
        self.stdout.write(self.style.SUCCESS(f"{len(created)} virtual sensor(s) created"))
