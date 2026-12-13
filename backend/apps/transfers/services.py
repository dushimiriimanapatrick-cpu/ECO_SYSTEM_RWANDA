"""Household-bin -> main-bin transfers (prompt §11)."""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.audit.services import audit
from apps.bins import services as bin_services
from apps.bins.models import Bin
from apps.collections.models import CollectionRecord, CollectionRequest
from apps.core.exceptions import BusinessRuleError
from apps.core.models import get_setting
from apps.notifications import services as notify

from .models import WasteTransfer


def record_transfer(collection_request, destination_main_bin, collector, weight_kg=None, transferred_at=None,
                    client_event_id=None, qr_code=None, notes=""):
    """Record a transfer for a collected request. Idempotent on ``client_event_id``."""
    if client_event_id:
        existing = WasteTransfer.objects.filter(client_event_id=client_event_id).first()
        if existing:
            if existing.collection_record.request_id != collection_request.pk:
                raise BusinessRuleError("client_event_id already used for another transfer.", code="duplicate_event", status_code=409)
            return existing

    now = timezone.now()
    transferred_at = transferred_at or now
    if transferred_at > now + timedelta(minutes=5):
        raise BusinessRuleError("Transfer time cannot be in the future.")

    with transaction.atomic():
        request = CollectionRequest.objects.select_for_update().get(pk=collection_request.pk)
        if request.assigned_collector_id != collector.pk:
            raise BusinessRuleError("You are not the collector of this request.", code="forbidden", status_code=403)
        record = CollectionRecord.objects.filter(request=request).first()
        if record is None or request.status != CollectionRequest.Status.COLLECTED:
            raise BusinessRuleError("Waste must be collected (and not yet transferred) before a transfer can be recorded.",
                                    code="invalid_transition", status_code=409)
        if hasattr(record, "transfer"):
            return record.transfer

        destination = Bin.objects.select_for_update().select_related("zone").get(pk=destination_main_bin.pk)
        if destination.category != Bin.Category.MAIN or not destination.is_active:
            raise BusinessRuleError("Destination must be an active main collection bin.")
        if destination.waste_type != record.waste_type:
            raise BusinessRuleError(
                f"Waste category mismatch: {record.get_waste_type_display()} waste cannot go into a "
                f"{destination.get_waste_type_display()} main bin.", code="category_mismatch",
            )
        if destination.zone_id != record.zone_id:
            raise BusinessRuleError("Destination main bin must be in the same zone as the collection.")
        if qr_code and qr_code.strip() != destination.code:
            raise BusinessRuleError("Scanned QR code does not match the selected main bin.", code="qr_mismatch")

        weight = Decimal(str(weight_kg)) if weight_kg is not None else record.weight_kg
        if weight <= 0:
            raise BusinessRuleError("Transfer weight must be greater than zero.")
        tolerance = get_setting("transfer.reconciliation_tolerance_percent") / Decimal("100")
        if weight > record.weight_kg * (1 + tolerance):
            raise BusinessRuleError(
                f"Transfer weight {weight} kg is more than the collected {record.weight_kg} kg (+{tolerance * 100:.0f}% tolerance)."
            )
        cap_tol = get_setting("bin.weight_tolerance_percent") / Decimal("100")
        projected = max(destination.current_weight_kg, destination.ledger_weight_kg) + weight
        if projected > destination.max_weight_kg * cap_tol:
            raise BusinessRuleError(
                f"Main bin {destination.code} cannot take {weight} kg (projected {projected} kg, capacity "
                f"{destination.max_weight_kg} kg). Choose another main bin or request a truck.", code="main_bin_full",
            )

        transfer = WasteTransfer.objects.create(
            collection_record=record, source_bin=record.bin, destination_main_bin=destination, collector=collector,
            zone=record.zone, waste_type=record.waste_type, weight_kg=weight, transferred_at=transferred_at,
            client_event_id=client_event_id, qr_verified=bool(qr_code), notes=notes,
        )
        destination.ledger_weight_kg = destination.ledger_weight_kg + weight
        destination.save(update_fields=["ledger_weight_kg", "updated_at"])
        request.status = CollectionRequest.Status.TRANSFERRED
        request.transferred_at = transferred_at
        request.save(update_fields=["status", "transferred_at", "updated_at"])
        audit("transfer.recorded", actor=collector, obj=transfer,
              changes={"request": request.code, "destination": destination.code, "weight_kg": str(weight)})

    notify.transfer_recorded(transfer)
    # If the household bin has already been verified empty by a fresh reading, close the request.
    request.refresh_from_db()
    if request.verification_reading_id and request.verification_reading.derived_status not in {"FULL", "ALMOST_FULL"}:
        from apps.collections.services import complete_request

        complete_request(request, actor=None, system=True)
    # Main bins without an IoT device track weight from this ledger.
    bin_services.refresh_main_bin_from_ledger(destination)
    return transfer
