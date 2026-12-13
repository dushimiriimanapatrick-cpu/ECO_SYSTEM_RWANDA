"""Turn on automatic truck dispatch in existing databases.

The setting used to default to false and did nothing. Rows that an administrator changed
(updated_by set) are left alone.
"""
from django.db import migrations


def enable(apps, schema_editor):
    SystemSetting = apps.get_model("core", "SystemSetting")
    SystemSetting.objects.filter(key="collection.auto_dispatch_trucks", updated_by__isnull=True).update(
        value="true", description="Full main bin: request a truck and assign the best available truck + driver automatically",
    )


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(enable, migrations.RunPython.noop)]
