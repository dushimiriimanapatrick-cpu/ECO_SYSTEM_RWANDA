"""REST API of the virtual sensor scenario simulator (see ``apps.iot.scenarios``).

GET  /api/iot/simulation/sensors/   zones + their sensors with saved configuration/status
POST /api/iot/simulation/run/       execute a run (all zones or selected zones/sensors)
POST /api/iot/simulation/reset/     clear saved configurations/statuses (history is kept)
GET  /api/iot/simulation/runs/      run history (+ /{id}/ with its results)
GET  /api/iot/simulation/results/   per-sensor history with filters
GET  /api/iot/simulation/session/         continuous simulation status
POST /api/iot/simulation/session/start/   start a continuous simulation (runs on the server)
POST /api/iot/simulation/session/stop/    stop it
"""
from django.db.models import Q
from django_filters import rest_framework as filters
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status, viewsets
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import scoping
from apps.core.models import get_setting
from apps.core.permissions import SUPERVISOR_ROLES, has_role

from . import scenarios
from .models import BinCondition, SensorDetection, SimulationOutcome, SimulationResult, SimulationRun


class CanUseSimulator(BasePermission):
    message = "The sensor simulator is disabled (System settings → iot.simulator_enabled)."

    def has_permission(self, request, view):
        if not has_role(request.user, *SUPERVISOR_ROLES):
            self.message = "Only administrators, platform staff and zone managers can use the sensor simulator."
            return False
        if request.method not in ("GET", "HEAD", "OPTIONS") and not get_setting("iot.simulator_enabled"):
            self.message = CanUseSimulator.message
            return False
        return True


# ------------------------------------------------------------------ serializers
class SensorConfigSerializer(serializers.Serializer):
    device = serializers.IntegerField(min_value=1, help_text="IoT device id (virtual sensor)")
    actual_fill_percent = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100, required=False, allow_null=True)
    actual_condition = serializers.ChoiceField(choices=BinCondition.choices, required=False, allow_blank=True)
    sensor_reading = serializers.ChoiceField(choices=SensorDetection.choices, required=False,
                                             help_text="Omit (with the level) to run the sensor with its saved level")

    def validate(self, attrs):
        if "sensor_reading" not in attrs:
            if attrs.get("actual_fill_percent") is not None or attrs.get("actual_condition"):
                raise serializers.ValidationError({"sensor_reading": "This field is required when a level is given."})
            return attrs
        scenarios.resolve_percent(attrs.get("actual_fill_percent"), attrs.get("actual_condition") or None)
        return attrs


class RunRequestSerializer(serializers.Serializer):
    scope = serializers.ChoiceField(choices=SimulationRun.Scope.choices)
    zones = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, default=list)
    sensors = SensorConfigSerializer(many=True, required=False, default=list)
    trigger = serializers.ChoiceField(choices=SimulationRun.Trigger.choices, default=SimulationRun.Trigger.MANUAL)
    apply_to_platform = serializers.BooleanField(
        default=True, help_text="Also send the sensor readings through the live IoT pipeline (monitoring, bins, collection requests)")
    step = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100, required=False, allow_null=True,
                                    help_text="Raise the saved level of each sensor by this many % (one step of the progression)")
    follow_level = serializers.BooleanField(default=False, help_text="Sensor reading follows the level (FULL at 100 %)")

    def validate(self, attrs):
        ids = [s["device"] for s in attrs["sensors"]]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError({"sensors": "A sensor is listed more than once."})
        if attrs["scope"] == SimulationRun.Scope.SELECTED_ZONES and not attrs["zones"]:
            raise serializers.ValidationError({"zones": "Select at least one zone."})
        return attrs


class SessionStartSerializer(RunRequestSerializer):
    interval_seconds = serializers.ChoiceField(choices=scenarios.SESSION_INTERVALS, default=5)
    duration_minutes = serializers.ChoiceField(choices=scenarios.SESSION_DURATIONS, default=15, help_text="0 = until stopped")
    fill_step = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100, default=0,
                                         help_text="Actual bin level added every cycle (%)")
    follow_level = serializers.BooleanField(default=False, help_text="Sensor reading follows the level (FULL at 100 %)")
    start_from_empty = serializers.BooleanField(
        default=False, help_text="Sensors restart at 0 % (bins still waiting for a collection stay full)")


class ResetRequestSerializer(serializers.Serializer):
    zones = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, default=list)


class SimulationResultSerializer(serializers.ModelSerializer):
    run_code = serializers.CharField(source="run.code", read_only=True)
    scope = serializers.CharField(source="run.scope", read_only=True)
    trigger = serializers.CharField(source="run.trigger", read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    bin_code = serializers.CharField(source="bin.code", read_only=True)
    bin_owner = serializers.SerializerMethodField()
    waste_type = serializers.CharField(source="bin.waste_type", read_only=True)
    device_code = serializers.CharField(source="device.device_id", read_only=True)
    actual_condition_label = serializers.CharField(source="get_actual_condition_display", read_only=True)
    outcome_label = serializers.CharField(source="get_outcome_display", read_only=True)
    notification_label = serializers.CharField(source="get_notification_status_display", read_only=True)

    class Meta:
        model = SimulationResult
        fields = ["id", "run", "run_code", "scope", "trigger", "created_at", "zone", "zone_name", "bin", "bin_code", "bin_owner",
                  "waste_type", "device", "device_code", "actual_fill_percent", "actual_condition", "actual_condition_label",
                  "sensor_reading", "outcome", "outcome_label", "notification_status", "notification_label",
                  "notifications_created", "message", "reported_fill_percent", "reading", "reading_disposition",
                  "bin_status_after", "collection_request_code"]
        read_only_fields = fields

    def get_bin_owner(self, obj):
        return scenarios.bin_owner(obj.bin)


class SimulationRunSerializer(serializers.ModelSerializer):
    started_by_name = serializers.CharField(source="started_by.display_name", read_only=True, default=None)
    zone_names = serializers.SerializerMethodField()

    class Meta:
        model = SimulationRun
        fields = ["id", "code", "scope", "trigger", "created_at", "started_by", "started_by_name", "zone_names", "zones_simulated",
                  "sensors_simulated", "correct_detections", "full_bin_alerts", "missed_detections", "false_positives",
                  "normal_operations", "notifications_created", "notifications_suppressed", "applied_to_platform", "zone_breakdown"]
        read_only_fields = fields

    def get_zone_names(self, obj):
        return [z.name for z in obj.zones.all()]


class SimulationRunDetailSerializer(SimulationRunSerializer):
    results = serializers.SerializerMethodField()

    class Meta(SimulationRunSerializer.Meta):
        fields = SimulationRunSerializer.Meta.fields + ["results"]
        read_only_fields = fields

    def get_results(self, obj):
        qs = obj.results.select_related("run", "zone", "bin__household", "bin__collection_point", "device").order_by("zone__name", "bin__code")
        return SimulationResultSerializer(qs, many=True).data


# ------------------------------------------------------------------ views
@extend_schema(responses=OpenApiTypes.OBJECT, tags=["iot-simulation"])
class SimulationSensorsView(APIView):
    """Zones in your scope with their sensors, saved scenario configuration and last outcome."""

    permission_classes = [CanUseSimulator]

    def get(self, request):
        data = scenarios.overview(request.user)
        data["enabled"] = bool(get_setting("iot.simulator_enabled"))
        return Response(data)


@extend_schema(request=RunRequestSerializer, responses=SimulationRunDetailSerializer, tags=["iot-simulation"])
class SimulationRunView(APIView):
    """Execute a scenario simulation run and return the run with its per-sensor results."""

    permission_classes = [CanUseSimulator]

    def post(self, request):
        s = RunRequestSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        run = scenarios.run_simulation(request.user, scope=d["scope"], zone_ids=d["zones"], sensors=d["sensors"], trigger=d["trigger"],
                                       apply_to_platform=d["apply_to_platform"], step=d.get("step"), follow_level=d["follow_level"])
        return Response(SimulationRunDetailSerializer(run).data, status=status.HTTP_201_CREATED)


@extend_schema(request=ResetRequestSerializer, responses=OpenApiTypes.OBJECT, tags=["iot-simulation"])
class SimulationResetView(APIView):
    """Reset virtual sensors to 'untested' with default configuration (0 %, NOT FULL). History is kept."""

    permission_classes = [CanUseSimulator]

    def post(self, request):
        s = ResetRequestSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response({"reset": scenarios.reset(request.user, s.validated_data["zones"])})


@extend_schema(responses=OpenApiTypes.OBJECT, tags=["iot-simulation"])
class SimulationSessionView(APIView):
    """Status of the latest continuous simulation (``session`` is null when none was ever started)."""

    permission_classes = [CanUseSimulator]

    def get(self, request):
        return Response({"session": scenarios.session_dict(scenarios.current_session())})


@extend_schema(request=SessionStartSerializer, responses=OpenApiTypes.OBJECT, tags=["iot-simulation"])
class SimulationSessionStartView(APIView):
    """Start a continuous simulation. The first cycle runs immediately, then every ``interval_seconds`` on the server."""

    permission_classes = [CanUseSimulator]

    def post(self, request):
        s = SessionStartSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        session = scenarios.start_session(
            request.user, scope=d["scope"], zone_ids=d["zones"], sensors=d["sensors"], apply_to_platform=d["apply_to_platform"],
            interval_seconds=int(d["interval_seconds"]), duration_minutes=int(d["duration_minutes"]), fill_step=d["fill_step"],
            follow_level=d["follow_level"], start_from_empty=d["start_from_empty"],
        )
        return Response({"session": scenarios.session_dict(session),
                         "run": SimulationRunDetailSerializer(session.last_run).data}, status=status.HTTP_201_CREATED)


@extend_schema(request=None, responses=OpenApiTypes.OBJECT, tags=["iot-simulation"])
class SimulationSessionStopView(APIView):
    permission_classes = [CanUseSimulator]

    def post(self, request):
        return Response({"session": scenarios.session_dict(scenarios.stop_session(request.user))})


def _zone_ids(user):
    return scoping.zones(user).values_list("id", flat=True)


class SimulationRunViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [CanUseSimulator]
    filterset_fields = {"scope": ["exact"], "trigger": ["exact"], "created_at": ["date__gte", "date__lte"]}
    ordering_fields = ["created_at"]

    def get_serializer_class(self):
        return SimulationRunDetailSerializer if self.action == "retrieve" else SimulationRunSerializer

    def get_queryset(self):
        user = self.request.user
        # a run gets its counters when it finishes; one still in progress has no sensors yet
        qs = SimulationRun.objects.filter(sensors_simulated__gt=0).select_related("started_by").prefetch_related("zones")
        if user.is_monitor_role:
            return qs
        return qs.filter(Q(started_by=user) | Q(results__zone_id__in=_zone_ids(user))).distinct()


class SimulationResultFilter(filters.FilterSet):
    date_from = filters.DateFilter(field_name="created_at", lookup_expr="date__gte")
    date_to = filters.DateFilter(field_name="created_at", lookup_expr="date__lte")
    scope = filters.ChoiceFilter(field_name="run__scope", choices=SimulationRun.Scope.choices)
    outcome = filters.ChoiceFilter(choices=SimulationOutcome.choices)
    notification_status = filters.ChoiceFilter(choices=SimulationResult.NotificationStatus.choices)

    class Meta:
        model = SimulationResult
        fields = ["run", "zone", "device", "bin", "outcome", "notification_status", "sensor_reading", "actual_condition"]


class SimulationResultViewSet(viewsets.ReadOnlyModelViewSet):
    """Simulation history: one row per sensor per run."""

    permission_classes = [CanUseSimulator]
    serializer_class = SimulationResultSerializer
    filterset_class = SimulationResultFilter
    search_fields = ["device__device_id", "bin__code", "run__code"]
    ordering_fields = ["created_at", "actual_fill_percent"]

    def get_queryset(self):
        return (SimulationResult.objects.filter(zone_id__in=_zone_ids(self.request.user))
                .select_related("run", "zone", "bin__household", "bin__collection_point", "device"))
