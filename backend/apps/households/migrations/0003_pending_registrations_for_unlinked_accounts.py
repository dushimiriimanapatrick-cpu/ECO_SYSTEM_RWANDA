"""Household accounts created in the app before registrations existed get a PENDING registration,
so they appear in the administrators' approval list."""
from django.db import migrations


def forwards(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    Registration = apps.get_model("households", "HouseholdRegistration")
    unlinked = (User.objects.filter(role="HOUSEHOLD", is_active=True, household_memberships__isnull=True)
                .exclude(household_registration__isnull=False))
    for u in unlinked:
        full = f"{u.first_name} {u.last_name}".strip()
        reg = Registration.objects.create(
            user=u, status="PENDING", household_name=f"{u.last_name or u.first_name or u.username} household",
            representative_name=full, contact_number=(u.phone_number or "")[:20], email=u.email or "",
            notes="Created automatically: this account registered in the app before home details were collected.",
            submitted_at=u.date_joined,
        )
        Registration.objects.filter(pk=reg.pk).update(code=f"REG-{reg.pk:06d}")


class Migration(migrations.Migration):
    dependencies = [
        ("households", "0002_household_registration"),
        ("accounts", "0001_initial"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
