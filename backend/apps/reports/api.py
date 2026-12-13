"""Report endpoints. Add ``?export=csv`` or ``?export=pdf`` to download.

Filters: start, end (YYYY-MM-DD), zone, waste_type, household, collector, vehicle.
Zone managers only ever see their own zones.
"""
from django.db.models import Count, Q, Sum
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Role
from apps.core import scoping
from apps.core.permissions import HasRole
from apps.households.models import Household
from apps.zones.models import Zone

from . import exporters, services

REPORT_ROLES = HasRole.of(Role.SUPER_ADMIN, Role.ADMIN, Role.PLATFORM_STAFF, Role.ZONE_MANAGER)


class _ReportView(APIView):
    permission_classes = [REPORT_ROLES]
    title = "Report"
    filename = "report"
    headers = []

    def filters(self):
        return services.ReportFilters.from_params(self.request.query_params, scoping.zone_ids_for(self.request.user))

    def build(self, filters):  # -> (payload, rows, summary)
        raise NotImplementedError

    @extend_schema(
        responses=OpenApiTypes.OBJECT, tags=["reports"],
        parameters=[OpenApiParameter(n, str) for n in ("start", "end", "zone", "waste_type", "household", "collector", "vehicle", "period", "export")],
    )
    def get(self, request):
        payload, rows, summary = self.build(self.filters())
        export = request.query_params.get("export")
        if export == "csv":
            return exporters.to_csv(self.filename, self.headers, rows)
        if export == "pdf":
            return exporters.to_pdf(self.filename, self.title, self.headers, rows, summary)
        return Response(payload)


class WasteReportView(_ReportView):
    title, filename = "Waste collection report", "waste_report"
    headers = [("zone", "Zone"), ("perishable", "Perishable (kg)"), ("non_perishable", "Non-perishable (kg)"), ("total", "Total (kg)"), ("collections", "Collections")]

    def build(self, f):
        period = self.request.query_params.get("period", "day")
        period = period if period in ("day", "week", "month") else "day"
        summary = services.waste_summary(f)
        by_zone = services.waste_by_zone(f)
        payload = {"summary": summary, "timeseries": services.waste_timeseries(f, period), "by_zone": by_zone,
                   "by_household": services.waste_by_household(f), "reconciliation": services.reconciliation(f)}
        return payload, by_zone, summary


class CollectionReportView(_ReportView):
    title, filename = "Collection performance report", "collection_report"
    headers = [("collector", "Collector"), ("collections", "Collections"), ("total_kg", "Total (kg)")]

    def build(self, f):
        perf = services.collection_performance(f)
        summary = {k: perf[k] for k in ("total_requests", "pending", "completed", "cancelled", "failed", "delayed", "completion_rate", "avg_response_minutes")}
        return perf, perf["collectors"], summary


class ZoneReportView(_ReportView):
    title, filename = "Zone report", "zone_report"
    headers = [("code", "Zone ID"), ("name", "Zone"), ("status", "Status"), ("households", "Households"), ("bins", "Household bins"),
               ("main_bins", "Main bins"), ("full_bins", "Full bins"), ("open_requests", "Open requests"), ("collected_kg", "Collected (kg)")]

    def build(self, f):
        zones = Zone.objects.all() if f.zones is None else Zone.objects.filter(pk__in=f.zones)
        if f.zone_id:
            zones = zones.filter(pk=f.zone_id)
        collected = {r["zone"]: r["total"] for r in services.collection_records(f).values("zone").annotate(total=Sum("weight_kg"))}
        rows = []
        for z in zones.annotate(
            households_n=Count("households", filter=Q(households__status="ACTIVE"), distinct=True),
            bins_n=Count("bins", filter=Q(bins__is_active=True, bins__category="HOUSEHOLD"), distinct=True),
            main_n=Count("bins", filter=Q(bins__is_active=True, bins__category="MAIN"), distinct=True),
            full_n=Count("bins", filter=Q(bins__is_active=True, bins__level_status="FULL"), distinct=True),
            open_n=Count("collection_requests", filter=Q(collection_requests__status__in=["PENDING", "ASSIGNED", "ACCEPTED", "ON_THE_WAY"]), distinct=True),
        ):
            rows.append({"id": z.id, "code": z.code, "name": z.name, "status": z.status, "households": z.households_n, "bins": z.bins_n,
                         "main_bins": z.main_n, "full_bins": z.full_n, "open_requests": z.open_n, "collected_kg": collected.get(z.id, 0)})
        return {"zones": rows}, rows, None


class IoTReportView(_ReportView):
    title, filename = "IoT device report", "iot_report"
    headers = [("device__device_id", "Device"), ("event_type", "Event"), ("n", "Count")]

    def build(self, f):
        data = services.iot_summary(f)
        summary = {k: data[k] for k in ("total_devices", "online", "offline", "never_seen", "total_readings")}
        return data, data["failures"], summary


class MainBinReportView(_ReportView):
    title, filename = "Main bin report", "main_bin_report"
    headers = [("code", "Main bin"), ("zone", "Zone"), ("waste_type", "Category"), ("current_weight_kg", "Weight (kg)"),
               ("fill_level_percent", "Fill %"), ("weight_utilization_percent", "Weight util. %"), ("incoming_transfers", "Transfers"),
               ("incoming_kg", "Incoming (kg)"), ("pickups", "Pickups"), ("picked_up_kg", "Picked up (kg)"), ("status", "Status")]

    def build(self, f):
        rows = services.main_bin_report(f)
        return {"main_bins": rows}, rows, None


class ReconciliationReportView(_ReportView):
    title, filename = "Waste ledger reconciliation", "reconciliation"
    headers = [("type", "Check"), ("reference", "Reference"), ("expected_kg", "Expected (kg)"), ("actual_kg", "Actual (kg)")]

    def build(self, f):
        data = services.reconciliation(f)
        summary = {**services.waste_summary(f), "collected_not_transferred_kg": data["collected_not_transferred_kg"]}
        return {**data, "ledgers": services.waste_summary(f)}, data["discrepancies"], summary


class HouseholdReportView(_ReportView):
    title, filename = "Household report", "household_report"
    headers = [("code", "Household ID"), ("name", "Household"), ("zone", "Zone"), ("status", "Status"), ("bins", "Active bins"),
               ("collections", "Collections"), ("collected_kg", "Collected (kg)"), ("registration_date", "Registered")]

    def build(self, f):
        qs = Household.objects.all() if f.zones is None else Household.objects.filter(zone_id__in=f.zones)
        if f.zone_id:
            qs = qs.filter(zone_id=f.zone_id)
        rec_filter = Q()
        if f.start:
            rec_filter &= Q(collection_records__collected_at__gte=f.start)
        if f.end:
            rec_filter &= Q(collection_records__collected_at__lte=f.end)
        if f.waste_type:
            rec_filter &= Q(collection_records__waste_type=f.waste_type)
        rows = [
            {"id": h.id, "code": h.code, "name": h.name, "zone": h.zone.name, "status": h.status, "bins": h.bins_n,
             "collections": h.col_n, "collected_kg": h.kg or 0, "registration_date": h.registration_date}
            for h in qs.select_related("zone").annotate(
                bins_n=Count("bins", filter=Q(bins__is_active=True), distinct=True),
                col_n=Count("collection_records", filter=rec_filter, distinct=True),
                kg=Sum("collection_records__weight_kg", filter=rec_filter),
            ).order_by("-col_n")
        ]
        summary = {"registered_households": len(rows), "active": sum(1 for r in rows if r["status"] == "ACTIVE"),
                   "with_two_bins": sum(1 for r in rows if r["bins"] >= 2)}
        return {"summary": summary, "households": rows}, rows, summary
