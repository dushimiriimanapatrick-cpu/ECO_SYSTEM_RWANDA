from django.core.management.base import BaseCommand, CommandError

from apps.iot.models import IoTDevice


class Command(BaseCommand):
    help = "Generate a new HTTP ingest API key for a device and print it once (only its hash is stored)."

    def add_arguments(self, parser):
        parser.add_argument("device_id")

    def handle(self, *args, **opts):
        device = IoTDevice.objects.filter(device_id=opts["device_id"]).first()
        if device is None:
            raise CommandError("Unknown device")
        key = device.rotate_api_key()
        self.stdout.write(f"New API key for {device.device_id} (store it in the device config; it is not shown again):")
        self.stdout.write(key)
