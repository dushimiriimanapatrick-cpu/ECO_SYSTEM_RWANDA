"""Report aggregation service.

Accounting rule (prompt §11/§19): "waste collected" is ALWAYS the sum of household
CollectionRecords. Transfers, truck pickups and facility deliveries are reported as
separate ledgers and compared in ``reconciliation()``, never added together.
"""
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek
from django.utils import timezone

from apps.bins.models import Bin, BinStatus, WasteType
from apps.collections.models import CollectionRecord, CollectionRequest, MainBinCollectionRequest
from apps.core.models import get_setting
from apps.households.models import Household
from apps.iot.models import DeviceEvent, IoTDevice, SensorReading
from apps.transfers.models import WasteTransfer
from apps.zones.models import Zone

ZERO = Decimal("0")


@dataclass
class ReportFilters:
    start: datetime | None = None
    end: datetime | None = None
    zones: object = None  # queryset/list of allowed zone ids (None = all)
    zone_id: int | None = None
    waste_type: str | None = None
    household_id: int | None = None
    collector_id: int | None = None
    vehicle_id: int | None = None

    @classmethod
    def from_params(cls, params, allowed_zones=None):
        def _date(name, end=False):
            raw = params.get(name)
            if not raw:
                return None
            try:
                d = datetime.strptime(raw, "%Y-%m-%d").date()
            except ValueError:
                return None
            dt = datetime.combine(d, time.max if end else time.min)
            return timezone.make_aware(dt)

        def _int(name):
            try:
                return int(params.get(name)) if params.get(name) else None
            except (TypeError, ValueError):
                return None

        waste_type = params.get("waste_type") if params.get("waste_type") in WasteType.values else None
        return cls(
            start=_date("start"), end=_date("end", end=True), zones=allowed_zones, zone_id=_int("zone"),
            waste_type=waste_type, household_id=_int("household"), collector_id=_int("collector"), vehicle_id=_int("vehicle"),
        )

    def apply(self, qs, date_field, zone_field="zone", waste_field="waste_type", household_field=None,
              collector_field=None, vehicle_field=None):
        if self.start:
            qs = qs.filter(**{f"{date_field}__gte": self.start})
        if self.end:
            qs = qs.filter(**{f"{date_field}__lte": self.end})
        if self.zones is not None:
            qs = qs.filter(**{f"{zone_field}__in": self.zones})
        if self.zone_id:
            qs = qs.filter(**{zone_field: self.zone_id})
        if self.waste_type and waste_field:
            qs = qs.filter(**{waste_field: self.waste_type})
        if self.household_id and household_field:
            qs = qs.filter(**{household_field: self.household_id})
        if self.collector_id and collector_field:
            qs = qs.filter(**{collector_field: self.collector_id})
        if self.vehicle_id and vehicle_field:
            qs = qs.filter(**{vehicle_field: self.vehicle_id})
        return qs


def _f(filters):
    return filters or ReportFilters()


def _q(value):
    return Decimal(value or 0).quantize(Decimal("0.01"))


def _sum(qs, field):
    return _q(qs.aggregate(total=Sum(field))["total"])


# ------------------------------------------------------------------ querysets
def collection_records(filters=None):
    return _f(filters).apply(CollectionRecord.objects.all(), "collected_at", household_field="household", collector_field="collector")


def transfers(filters=None):
    return _f(filters).apply(WasteTransfer.objects.all(), "transferred_at", collector_field="collector")


def truck_pickups(filters=None):
    return _f(filters).apply(
        MainBinCollectionRequest.objects.filter(picked_up_at__isnull=False), "picked_up_at", vehicle_field="vehicle"
    )


# ------------------------------------------------------------------ waste
def waste_summary(filters=None):
    records = collection_records(filters)
    pickups = truck_pickups(filters)
    return {
        "total_collected_kg": _sum(records, "weight_kg"),
        "perishable_kg": _sum(records.filter(waste_type=WasteType.PERISHABLE), "weight_kg"),
        "non_perishable_kg": _sum(records.filter(waste_type=WasteType.NON_PERISHABLE), "weight_kg"),
        "collections_count": records.count(),
        "transferred_to_main_bins_kg": _sum(transfers(filters), "weight_kg"),
        "transported_by_trucks_kg": _sum(pickups, "pickup_weight_kg"),
        "delivered_to_facilities_kg": _sum(pickups.filter(delivered_at__isnull=False), "delivered_weight_kg"),
    }


def waste_timeseries(filters=None, period="day", days=30):
    filters = _f(filters)
    if filters.start is None:
        filters = ReportFilters(**{**filters.__dict__, "start": timezone.now() - timedelta(days=days)})
    trunc = {"day": TruncDate, "week": TruncWeek, "month": TruncMonth}[period]
    rows = (
        collection_records(filters).annotate(bucket=trunc("collected_at")).values("bucket", "waste_type")
        .annotate(total=Sum("weight_kg")).order_by("bucket")
    )
    buckets = {}
    for row in rows:
        key = row["bucket"].date().isoformat() if hasattr(row["bucket"], "date") else row["bucket"].isoformat()
        buckets.setdefault(key, {"PERISHABLE": ZERO, "NON_PERISHABLE": ZERO})[row["waste_type"]] = row["total"]
    labels = sorted(buckets)
    return {
        "labels": labels,
        "perishable": [float(buckets[k]["PERISHABLE"]) for k in labels],
        "non_perishable": [float(buckets[k]["NON_PERISHABLE"]) for k in labels],
    }


def waste_by_zone(filters=None):
    rows = collection_records(filters).values("zone__name").annotate(
        total=Sum("weight_kg"),
        perishable=Sum("weight_kg", filter=Q(waste_type=WasteType.PERISHABLE)),
        non_perishable=Sum("weight_kg", filter=Q(waste_type=WasteType.NON_PERISHABLE)),
        collections=Count("id"),
    ).order_by("-total")
    return [{"zone": r["zone__name"], "total": _q(r["total"]), "perishable": _q(r["perishable"]),
             "non_perishable": _q(r["non_perishable"]), "collections": r["collections"]} for r in rows]


def waste_by_household(filters=None, limit=50):
    rows = collection_records(filters).values("household__code", "household__name", "zone__name").annotate(
        total=Sum("weight_kg"), collections=Count("id")
    ).order_by("-total")[:limit]
    return [{**r, "total": _q(r["total"])} for r in rows]


# ------------------------------------------------------------------ collections
def collection_performance(filters=None):
    filters = _f(filters)
    reqs = filters.apply(CollectionRequest.objects.all(), "created_at", household_field="household", collector_field="assigned_collector")
    by_status = dict(reqs.values_list("status").annotate(n=Count("id")))
    response = reqs.filter(collected_at__isnull=False).annotate(
        dur=ExpressionWrapper(F("collected_at") - F("created_at"), output_field=DurationField())
    ).aggregate(avg=Avg("dur"))["avg"]
    collectors = (
        collection_records(filters).values("collector__id", "collector__first_name", "collector__last_name", "collector__username")
        .annotate(collections=Count("id"), total_kg=Sum("weight_kg")).order_by("-collections")
    )
    mbr = filters.apply(MainBinCollectionRequest.objects.all(), "created_at", vehicle_field="vehicle")
    trucks = (
        mbr.filter(vehicle__isnull=False).values("vehicle__registration_number")
        .annotate(trips=Count("id", filter=Q(status="COMPLETED")), kg=Sum("pickup_weight_kg")).order_by("-trips")
    )
    total = reqs.count()
    completed = by_status.get("COMPLETED", 0)
    return {
        "total_requests": total,
        "by_status": by_status,
        "pending": sum(by_status.get(s, 0) for s in CollectionRequest.OPEN_STATUSES),
        "completed": completed,
        "cancelled": by_status.get("CANCELLED", 0),
        "failed": by_status.get("FAILED", 0),
        "delayed": reqs.filter(is_delayed=True).count(),
        "completion_rate": round(completed / total * 100, 1) if total else 0,
        "avg_response_minutes": round(response.total_seconds() / 60, 1) if response else None,
        "collectors": [
            {
                "collector": (f"{c['collector__first_name']} {c['collector__last_name']}".strip() or c["collector__username"]),
                "collector_id": c["collector__id"], "collections": c["collections"], "total_kg": _q(c["total_kg"]),
            }
            for c in collectors
        ],
        "trucks": list(trucks),
        "main_bin_requests_by_status": dict(mbr.values_list("status").annotate(n=Count("id"))),
    }


# ------------------------------------------------------------------ IoT
def iot_summary(filters=None):
    filters = _f(filters)
    devices = IoTDevice.objects.filter(is_active=True)
    if filters.zones is not None:
        devices = devices.filter(bin__zone__in=filters.zones)
    if filters.zone_id:
        devices = devices.filter(bin__zone_id=filters.zone_id)
    readings = filters.apply(SensorReading.objects.all(), "recorded_at", zone_field="bin__zone", waste_field="bin__waste_type")
    events = DeviceEvent.objects.filter(device__in=devices)
    if filters.start:
        events = events.filter(created_at__gte=filters.start)
    if filters.end:
        events = events.filter(created_at__lte=filters.end)
    by_status = dict(devices.values_list("connection_status").annotate(n=Count("id")))
    return {
        "total_devices": devices.count(),
        "online": by_status.get("ONLINE", 0),
        "offline": by_status.get("OFFLINE", 0),
        "never_seen": by_status.get("NEVER_SEEN", 0),
        "readings_by_disposition": dict(readings.values_list("disposition").annotate(n=Count("id"))),
        "total_readings": readings.count(),
        "failures": list(
            events.filter(event_type__in=["OFFLINE", "ALERT", "ABNORMAL_READING", "AUTH_FAILURE"])
            .values("device__device_id", "event_type").annotate(n=Count("id")).order_by("-n")[:50]
        ),
    }


def fill_distribution(zones=None, category=None):
    qs = Bin.objects.filter(is_active=True)
    if zones is not None:
        qs = qs.filter(zone__in=zones)
    if category:
        qs = qs.filter(category=category)
    counts = dict(qs.values_list("level_status").annotate(n=Count("id")))
    order = [BinStatus.EMPTY, BinStatus.NORMAL, BinStatus.FILLING, BinStatus.ALMOST_FULL, BinStatus.FULL]
    return {"labels": [s.label for s in order], "values": [counts.get(s.value, 0) for s in order]}


# ------------------------------------------------------------------ main bins
def main_bin_report(filters=None):
    filters = _f(filters)
    bins = Bin.objects.filter(category=Bin.Category.MAIN, is_active=True).select_related("zone", "collection_point")
    if filters.zones is not None:
        bins = bins.filter(zone__in=filters.zones)
    if filters.zone_id:
        bins = bins.filter(zone_id=filters.zone_id)
    if filters.waste_type:
        bins = bins.filter(waste_type=filters.waste_type)
    rows = []
    for b in bins:
        incoming = filters.apply(WasteTransfer.objects.filter(destination_main_bin=b), "transferred_at")
        pickups = filters.apply(MainBinCollectionRequest.objects.filter(main_bin=b, picked_up_at__isnull=False), "picked_up_at")
        rows.append({
            "code": b.code, "zone": b.zone.name, "collection_point": str(b.collection_point), "waste_type": b.waste_type,
            "current_weight_kg": b.current_weight_kg, "fill_level_percent": b.fill_level_percent,
            "weight_utilization_percent": b.weight_utilization_percent, "ledger_weight_kg": b.ledger_weight_kg,
            "status": b.status, "incoming_transfers": incoming.count(), "incoming_kg": _sum(incoming, "weight_kg"),
            "pickups": pickups.count(), "picked_up_kg": _sum(pickups, "pickup_weight_kg"),
        })
    return rows


# ------------------------------------------------------------------ reconciliation
def reconciliation(filters=None):
    """Compare the four ledgers and list discrepancies beyond the configured tolerance."""
    tolerance = get_setting("transfer.reconciliation_tolerance_percent") / Decimal("100")
    records = collection_records(filters)
    untransferred = records.filter(transfer__isnull=True)
    discrepancies = []
    for t in transfers(filters).select_related("collection_record"):
        collected = t.collection_record.weight_kg
        if collected and abs(t.weight_kg - collected) > collected * tolerance:
            discrepancies.append({"type": "transfer_vs_collection", "reference": t.code, "expected_kg": collected, "actual_kg": t.weight_kg})
    for p in truck_pickups(filters).prefetch_related("included_transfers"):
        ledger = sum((t.weight_kg for t in p.included_transfers.all()), ZERO)
        if ledger and p.pickup_weight_kg is not None and abs(p.pickup_weight_kg - ledger) > ledger * tolerance:
            discrepancies.append({"type": "pickup_vs_transfers", "reference": p.code, "expected_kg": ledger, "actual_kg": p.pickup_weight_kg})
        if p.delivered_weight_kg is not None and p.pickup_weight_kg and abs(p.delivered_weight_kg - p.pickup_weight_kg) > p.pickup_weight_kg * tolerance:
            discrepancies.append({"type": "delivery_vs_pickup", "reference": p.code, "expected_kg": p.pickup_weight_kg, "actual_kg": p.delivered_weight_kg})
    return {
        "tolerance_percent": tolerance * 100,
        "collected_not_transferred_kg": _sum(untransferred, "weight_kg"),
        "collected_not_transferred_count": untransferred.count(),
        "discrepancies": discrepancies,
    }


# ------------------------------------------------------------------ dashboard KPIs
def dashboard_kpis(zones=None):
    def scoped(qs, field="zone"):
        return qs.filter(**{f"{field}__in": zones}) if zones is not None else qs

    bins = scoped(Bin.objects.filter(is_active=True))
    devices = IoTDevice.objects.filter(is_active=True)
    if zones is not None:
        devices = devices.filter(bin__zone__in=zones)
    summary = waste_summary(ReportFilters(zones=zones))
    from apps.accounts.models import Role, User

    active_collectors = User.objects.filter(role=Role.WASTE_COLLECTOR, is_active=True)
    active_drivers = User.objects.filter(role=Role.DRIVER, is_active=True)
    if zones is not None:
        active_collectors = active_collectors.filter(zone_assignments__zone__in=zones, zone_assignments__is_active=True).distinct()
        active_drivers = active_drivers.filter(truck_pickups__zone__in=zones).distinct()
    return {
        "households": scoped(Household.objects.filter(status="ACTIVE")).count(),
        "zones": Zone.objects.filter(pk__in=zones).count() if zones is not None else Zone.objects.count(),
        "bins_total": bins.filter(category="HOUSEHOLD").count(),
        "bins_perishable": bins.filter(category="HOUSEHOLD", waste_type=WasteType.PERISHABLE).count(),
        "bins_non_perishable": bins.filter(category="HOUSEHOLD", waste_type=WasteType.NON_PERISHABLE).count(),
        "main_bins": bins.filter(category="MAIN").count(),
        "bins_full": bins.filter(level_status=BinStatus.FULL).count(),
        "pending_requests": scoped(CollectionRequest.objects.filter(status__in=CollectionRequest.OPEN_STATUSES)).count(),
        "pending_truck_requests": scoped(MainBinCollectionRequest.objects.filter(status__in=MainBinCollectionRequest.OPEN_STATUSES)).count(),
        "completed_collections": scoped(CollectionRequest.objects.filter(status="COMPLETED")).count(),
        "delayed_requests": scoped(CollectionRequest.objects.filter(status__in=CollectionRequest.OPEN_STATUSES, is_delayed=True)).count(),
        "active_collectors": active_collectors.count(),
        "active_drivers": active_drivers.count(),
        "devices_online": devices.filter(connection_status="ONLINE").count(),
        "devices_offline": devices.filter(connection_status="OFFLINE").count(),
        "devices_never_seen": devices.filter(connection_status="NEVER_SEEN").count(),
        **{k: summary[k] for k in ("total_collected_kg", "perishable_kg", "non_perishable_kg")},
    }
