"""Create the LED traffic-light threshold settings so they appear in System settings on existing databases."""
from django.db import migrations

LED_SETTINGS = {
    "iot.led.yellow_percent": ("80", "Bin LED (traffic light): GREEN below this fill level (%), YELLOW from it"),
    "iot.led.red_percent": ("95", "Bin LED (traffic light): RED from this fill level (%)"),
}


def create(apps, schema_editor):
    SystemSetting = apps.get_model("core", "SystemSetting")
    for key, (value, description) in LED_SETTINGS.items():
        SystemSetting.objects.get_or_create(
            key=key, defaults={"value": value, "value_type": "decimal", "category": "thresholds", "description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("core", "0002_enable_workflow_automation")]
    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
