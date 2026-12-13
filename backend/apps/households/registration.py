"""Household self-registration from the mobile app → approval by an administrator.

1. The person creates an account in the app and tells us where they live (zone, address, GPS).
   A PENDING ``HouseholdRegistration`` is stored and administrators / zone managers are notified.
2. An administrator approves it: the Household is created, the account linked as primary member and
   both bins (perishable + non-perishable) are created. Optionally a collector is made responsible
   for the bins; otherwise the zone's collectors get the collection requests automatically.
3. The household is notified (in-app + push) and its app shows the bins.
A rejected registration can be corrected in the app and submitted again.
"""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import audit
from apps.notifications import services as notify

from .models import Household, HouseholdMember, HouseholdRegistration

R = HouseholdRegistration.Status
DETAIL_FIELDS = ("household_name", "representative_name", "contact_number", "email", "zone", "village",
                 "address_line", "latitude", "longitude", "notes")


def validate_location(lat, lng):
    if (lat is None) != (lng is None):
        raise ValidationError({"latitude": "Provide both latitude and longitude, or neither."})
    if lat is not None and not (Decimal("-3.0") <= Decimal(str(lat)) <= Decimal("-1.0") and Decimal("28.8") <= Decimal(str(lng)) <= Decimal("31.0")):
        raise ValidationError({"latitude": "This location is outside Rwanda."})


def _fill_zone(reg):
    """Find the zone from the GPS point or village when the household did not choose one."""
    if reg.zone_id is None:
        from apps.zones.geo import zone_for

        reg.zone = zone_for(reg.latitude, reg.longitude, reg.village)


def submit(user, details, actor=None, notify_staff=True):
    """Create or update the registration of ``user`` and (re)send it for approval."""
    if user.household_memberships.filter(is_active=True).exists():
        raise ValidationError({"non_field_errors": ["This account is already linked to a household."]})
    validate_location(details.get("latitude"), details.get("longitude"))
    with transaction.atomic():
        reg = HouseholdRegistration.objects.select_for_update().filter(user=user).first() or HouseholdRegistration(user=user)
        if reg.pk and reg.status == R.APPROVED:
            raise ValidationError({"non_field_errors": ["This registration is already approved."]})
        for f in DETAIL_FIELDS:
            if f in details:
                setattr(reg, f, details[f] if details[f] is not None or f in ("zone", "village", "latitude", "longitude") else "")
        full = f"{user.first_name} {user.last_name}".strip()
        reg.household_name = (reg.household_name or f"{user.last_name or user.first_name or user.username} household")[:150]
        reg.representative_name = reg.representative_name or full
        reg.contact_number = reg.contact_number or (getattr(user, "phone_number", "") or "")[:20]
        reg.email = reg.email or user.email or ""
        if "zone" in details and details["zone"] is None:
            reg.zone = None
        _fill_zone(reg)
        resubmitted = reg.pk is not None and reg.status == R.REJECTED
        reg.status, reg.rejection_reason, reg.submitted_at = R.PENDING, "", timezone.now()
        reg.save()
    audit("household_registration.resubmitted" if resubmitted else "household_registration.submitted", actor=actor or user, obj=reg)
    if notify_staff:
        notify.household_registration_submitted(reg)
    return reg


def link_existing(user, household, actor=None):
    """An admin linked the account to a household by hand: close its pending registration."""
    HouseholdRegistration.objects.filter(user=user).exclude(status=R.APPROVED).update(
        status=R.APPROVED, household=household, reviewed_by=actor, reviewed_at=timezone.now(), rejection_reason="",
    )


def approve(reg, actor, *, data, request=None):
    """Create the household (+ bins), link the account, optionally make a collector responsible, notify."""
    from apps.bins.api import set_bin_collector, validate_collector

    from .api import HouseholdSerializer

    if reg.status == R.APPROVED:
        raise ValidationError({"non_field_errors": ["This registration is already approved."]})
    if reg.user.household_memberships.filter(is_active=True).exists():
        raise ValidationError({"non_field_errors": ["This account is already linked to a household."]})
    collector = data.pop("collector", None)
    payload = {
        "name": data.get("household_name") or reg.household_name,
        "representative_name": data.get("representative_name", reg.representative_name),
        "contact_number": data.get("contact_number") or reg.contact_number or "-",
        "email": data.get("email", reg.email),
        "zone": getattr(data.get("zone"), "pk", None) or reg.zone_id,
        "village": getattr(data.get("village"), "pk", None) if "village" in data else reg.village_id,
        "address_line": data.get("address_line", reg.address_line),
        "latitude": data.get("latitude", reg.latitude), "longitude": data.get("longitude", reg.longitude),
        "bin_perishable": data.get("bin_perishable", data.get("provision_bins", True)),
        "bin_non_perishable": data.get("bin_non_perishable", data.get("provision_bins", True)),
        "primary_user": reg.user_id,
    }
    if not payload["zone"]:
        raise ValidationError({"zone": "Choose the zone of this household."})
    if collector is not None:
        from apps.zones.models import Zone

        try:
            validate_collector(collector, zone=Zone.objects.get(pk=payload["zone"]))
        except ValidationError as exc:
            raise ValidationError({"collector": exc.detail})
    with transaction.atomic():
        s = HouseholdSerializer(data=payload, context={"request": request})
        s.is_valid(raise_exception=True)
        household = s.save(registered_by=actor)
        bins = list(household.bins.filter(is_active=True))
        if collector is not None and bins:
            set_bin_collector(bins, collector, actor)
        reg.status, reg.household, reg.reviewed_by, reg.reviewed_at = R.APPROVED, household, actor, timezone.now()
        reg.rejection_reason = ""
        reg.save()
    audit("household_registration.approved", actor=actor, obj=reg, changes={"household": household.code,
          "bins": [b.code for b in bins], "collector": getattr(collector, "username", None)})
    notify.household_registration_approved(reg, household, bins, collector)
    return household


def auto_approve(reg):
    """Self-registration: create the household and both bins immediately (setting
    ``households.auto_approve_registrations``). Returns the household, or None when it stays PENDING
    (zone unknown, setting off, or invalid details) and staff must review it."""
    import logging

    from apps.core.models import get_setting

    if not get_setting("households.auto_approve_registrations") or reg.zone_id is None or reg.status != R.PENDING:
        return None
    try:
        household = approve(reg, None, data={})
    except ValidationError as exc:
        logging.getLogger("ecosmart.households").info("Registration %s left for manual approval: %s", reg.code, exc.detail)
        return None
    notify.household_auto_registered(reg, household, list(household.bins.filter(is_active=True)))
    return household


def reject(reg, actor, reason):
    if reg.status != R.PENDING:
        raise ValidationError({"non_field_errors": ["Only registrations waiting for approval can be rejected."]})
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Tell the household why, so they can correct it."})
    reg.status, reg.rejection_reason, reg.reviewed_by, reg.reviewed_at = R.REJECTED, reason[:500], actor, timezone.now()
    reg.save()
    audit("household_registration.rejected", actor=actor, obj=reg, changes={"reason": reason[:500]})
    notify.household_registration_rejected(reg)
    return reg


def status_for(user):
    """What the household app shows before / after approval."""
    reg = HouseholdRegistration.objects.filter(user=user).select_related("zone", "household").first()
    if reg is None:
        return None
    return {
        "id": reg.id, "code": reg.code, "status": reg.status, "status_label": reg.get_status_display(),
        "household_name": reg.household_name, "representative_name": reg.representative_name,
        "contact_number": reg.contact_number, "email": reg.email, "zone": reg.zone_id,
        "zone_name": reg.zone.name if reg.zone_id else None, "address_line": reg.address_line,
        "latitude": str(reg.latitude) if reg.latitude is not None else None,
        "longitude": str(reg.longitude) if reg.longitude is not None else None,
        "notes": reg.notes, "rejection_reason": reg.rejection_reason, "submitted_at": reg.submitted_at,
        "reviewed_at": reg.reviewed_at, "household_code": reg.household.code if reg.household_id else None,
    }
