from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.accounts.models import Role, User
from apps.audit.services import audit
from apps.bins.models import Bin
from apps.core import scoping
from apps.vehicles.models import DisposalFacility, Vehicle
from apps.core.permissions import DISPATCH_ROLES, SUPERVISOR_ROLES, HasRole, ReadScopedWriteRoles

from . import services
from .models import CollectionRecord, CollectionRequest, CollectionSchedule, CollectionTask, MainBinCollectionRequest, Priority, Trigger


class CollectionTaskSerializer(serializers.ModelSerializer):
    collector_name = serializers.CharField(source="collector.display_name", read_only=True)

    class Meta:
        model = CollectionTask
        fields = ["id", "collector", "collector_name", "status", "auto_assigned", "created_at", "responded_at"]


class CollectionRecordSerializer(serializers.ModelSerializer):
    request_code = serializers.CharField(source="request.code", read_only=True)
    bin_code = serializers.CharField(source="bin.code", read_only=True)
    household_name = serializers.CharField(source="household.name", read_only=True)
    collector_name = serializers.CharField(source="collector.display_name", read_only=True)
    transfer_code = serializers.SerializerMethodField()

    class Meta:
        model = CollectionRecord
        fields = ["id", "request", "request_code", "bin", "bin_code", "household", "household_name", "zone", "collector",
                  "collector_name", "waste_type", "weight_kg", "weight_source", "sensor_weight_kg", "fill_level_before",
                  "collected_at", "synced_at", "qr_verified", "notes", "transfer_code"]

    def get_transfer_code(self, obj):
        t = getattr(obj, "transfer", None)
        return t.code if t else None


class CollectionRequestSerializer(serializers.ModelSerializer):
    bin_code = serializers.CharField(source="bin.code", read_only=True)
    household_name = serializers.CharField(source="household.name", read_only=True)
    household_code = serializers.CharField(source="household.code", read_only=True)
    household_address = serializers.CharField(source="household.address_line", read_only=True)
    household_contact = serializers.SerializerMethodField()
    latitude = serializers.DecimalField(source="household.latitude", max_digits=9, decimal_places=6, read_only=True)
    longitude = serializers.DecimalField(source="household.longitude", max_digits=9, decimal_places=6, read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    collector_name = serializers.CharField(source="assigned_collector.display_name", read_only=True, default=None)
    current_fill_level = serializers.DecimalField(source="bin.fill_level_percent", max_digits=5, decimal_places=2, read_only=True)
    current_weight_kg = serializers.DecimalField(source="bin.current_weight_kg", max_digits=8, decimal_places=2, read_only=True)
    record = CollectionRecordSerializer(read_only=True)
    tasks = CollectionTaskSerializer(many=True, read_only=True)
    response_minutes = serializers.FloatField(read_only=True)
    bin_id = serializers.PrimaryKeyRelatedField(source="bin", queryset=Bin.objects.filter(category="HOUSEHOLD", is_active=True), write_only=True)

    class Meta:
        model = CollectionRequest
        fields = [
            "id", "code", "bin", "bin_id", "bin_code", "household", "household_name", "household_code", "household_address",
            "household_contact", "latitude", "longitude", "zone", "zone_name", "waste_type", "weight_at_request_kg",
            "fill_level_at_request", "current_fill_level", "current_weight_kg", "status", "priority", "trigger",
            "assigned_collector", "collector_name", "deadline", "is_delayed", "created_at", "assigned_at", "accepted_at",
            "started_at", "collected_at", "transferred_at", "completed_at", "cancelled_at", "status_reason", "notes",
            "verification_reading", "response_minutes", "record", "tasks",
        ]
        read_only_fields = [f for f in fields if f not in ("bin_id", "priority", "notes")]

    def get_household_contact(self, obj):
        user = self.context["request"].user
        # Contact numbers are personal data: only the assigned collector and supervisors see them.
        if user.role in SUPERVISOR_ROLES or obj.assigned_collector_id == user.pk:
            return obj.household.contact_number
        return None


class _ActionSerializers:
    class Assign(serializers.Serializer):
        collector = serializers.PrimaryKeyRelatedField(queryset=User.objects.filter(role=Role.WASTE_COLLECTOR, is_active=True))

    class Reason(serializers.Serializer):
        reason = serializers.CharField(max_length=255)

    class Collect(serializers.Serializer):
        weight_kg = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True, min_value=0)
        collected_at = serializers.DateTimeField(required=False, allow_null=True)
        client_event_id = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
        qr_code = serializers.CharField(max_length=40, required=False, allow_null=True, allow_blank=True)
        notes = serializers.CharField(required=False, allow_blank=True)
        latitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)
        longitude = serializers.DecimalField(max_digits=9, decimal_places=6, required=False, allow_null=True)

    class Priority(serializers.Serializer):
        priority = serializers.ChoiceField(choices=Priority.choices)


A = _ActionSerializers
COLLECTOR = HasRole.of(Role.WASTE_COLLECTOR)
SUPERVISOR = HasRole.of(*SUPERVISOR_ROLES)


class CollectionRequestViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = CollectionRequestSerializer
    permission_classes = [ReadScopedWriteRoles]
    write_roles = SUPERVISOR_ROLES + (Role.HOUSEHOLD,)
    filterset_fields = {"status": ["exact", "in"], "zone": ["exact"], "waste_type": ["exact"], "priority": ["exact"], "bin": ["exact"],
                        "assigned_collector": ["exact"], "household": ["exact"], "is_delayed": ["exact"], "created_at": ["gte", "lte"]}
    search_fields = ["code", "bin__code", "household__name", "household__code"]
    ordering_fields = ["created_at", "priority", "deadline", "status"]

    def get_queryset(self):
        qs = scoping.collection_requests(self.request.user).select_related("record").prefetch_related("tasks__collector")
        if self.request.query_params.get("open") in ("1", "true"):
            qs = qs.filter(status__in=CollectionRequest.OPEN_STATUSES)
        return qs

    def _check_zone_supervisor(self, req):
        ids = scoping.managed_zone_ids(self.request.user)
        if ids is not None and req.zone_id not in ids:
            raise PermissionDenied("You do not manage this zone.")

    def create(self, request, *args, **kwargs):
        """Manual request (household 'extra pickup' or supervisor). Deduplicated like automatic ones."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        bin_obj = serializer.validated_data["bin"]
        if not scoping.bins(request.user).filter(pk=bin_obj.pk).exists():
            raise PermissionDenied("You cannot request collection for this bin.")
        if request.user.role == Role.ZONE_MANAGER and bin_obj.zone_id not in (scoping.managed_zone_ids(request.user) or []):
            raise PermissionDenied("You do not manage this zone.")
        req = services.ensure_collection_request(
            bin_obj, trigger=Trigger.MANUAL, created_by=request.user,
            priority=serializer.validated_data.get("priority"), notes=serializer.validated_data.get("notes", ""),
        )
        return Response(self.get_serializer(req).data, status=status.HTTP_201_CREATED)

    def _respond(self, req):
        req.refresh_from_db()
        return Response(self.get_serializer(req).data)

    @action(detail=True, methods=["post"], permission_classes=[SUPERVISOR])
    def assign(self, request, pk=None):
        req = self.get_object()
        self._check_zone_supervisor(req)
        s = A.Assign(data=request.data)
        s.is_valid(raise_exception=True)
        services.assign_collector(req, s.validated_data["collector"], actor=request.user)
        return self._respond(req)

    @action(detail=True, methods=["post"], permission_classes=[COLLECTOR])
    def accept(self, request, pk=None):
        req = self.get_object()
        services.accept_request(req, request.user)
        return self._respond(req)

    @action(detail=True, methods=["post"], permission_classes=[COLLECTOR])
    def decline(self, request, pk=None):
        req = self.get_object()
        services.decline_request(req, request.user, request.data.get("reason", ""))
        return Response({"detail": "Declined. The request returns to the supervisor queue."})

    @action(detail=True, methods=["post"], permission_classes=[COLLECTOR])
    def start(self, request, pk=None):
        req = self.get_object()
        services.start_request(req, request.user)
        return self._respond(req)

    @action(detail=True, methods=["post"], permission_classes=[COLLECTOR])
    def collect(self, request, pk=None):
        """Confirm collection. Supports offline replay via client_event_id + original collected_at."""
        req = self.get_object()
        s = A.Collect(data=request.data)
        s.is_valid(raise_exception=True)
        services.confirm_collection(req, request.user, **{k: v for k, v in s.validated_data.items() if v not in (None, "") or k == "weight_kg"})
        return self._respond(req)

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        req = self.get_object()
        if request.user.role not in SUPERVISOR_ROLES + (Role.WASTE_COLLECTOR,):
            raise PermissionDenied()
        if request.user.role in SUPERVISOR_ROLES:
            self._check_zone_supervisor(req)
        services.complete_request(req, actor=request.user)
        return self._respond(req)

    @action(detail=True, methods=["post"], permission_classes=[SUPERVISOR])
    def cancel(self, request, pk=None):
        req = self.get_object()
        self._check_zone_supervisor(req)
        s = A.Reason(data=request.data)
        s.is_valid(raise_exception=True)
        services.cancel_request(req, request.user, s.validated_data["reason"])
        return self._respond(req)

    @action(detail=True, methods=["post"])
    def fail(self, request, pk=None):
        req = self.get_object()
        if request.user.role not in SUPERVISOR_ROLES + (Role.WASTE_COLLECTOR,):
            raise PermissionDenied()
        s = A.Reason(data=request.data)
        s.is_valid(raise_exception=True)
        services.fail_request(req, request.user, s.validated_data["reason"])
        return self._respond(req)

    @action(detail=True, methods=["post"], permission_classes=[SUPERVISOR])
    def priority(self, request, pk=None):
        req = self.get_object()
        self._check_zone_supervisor(req)
        s = A.Priority(data=request.data)
        s.is_valid(raise_exception=True)
        services.set_priority(req, s.validated_data["priority"], request.user)
        return self._respond(req)


class CollectionRecordViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CollectionRecordSerializer
    filterset_fields = {"zone": ["exact"], "waste_type": ["exact"], "collector": ["exact"], "household": ["exact"], "collected_at": ["gte", "lte"]}
    search_fields = ["request__code", "bin__code", "household__name"]

    def get_queryset(self):
        return scoping.collection_records(self.request.user).select_related("transfer")


class CollectionScheduleSerializer(serializers.ModelSerializer):
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    weekday_name = serializers.CharField(source="get_weekday_display", read_only=True)

    class Meta:
        model = CollectionSchedule
        fields = ["id", "zone", "zone_name", "waste_type", "weekday", "weekday_name", "start_time", "end_time", "is_active", "notes", "updated_at"]

    def validate(self, attrs):
        start, end = attrs.get("start_time", getattr(self.instance, "start_time", None)), attrs.get("end_time", getattr(self.instance, "end_time", None))
        if start and end and end <= start:
            raise serializers.ValidationError({"end_time": "End time must be after start time."})
        return attrs


class CollectionScheduleViewSet(viewsets.ModelViewSet):
    serializer_class = CollectionScheduleSerializer
    permission_classes = [ReadScopedWriteRoles]
    write_roles = (Role.SUPER_ADMIN, Role.ADMIN, Role.ZONE_MANAGER)
    filterset_fields = ["zone", "waste_type", "weekday", "is_active"]

    def get_queryset(self):
        qs = CollectionSchedule.objects.select_related("zone")
        ids = scoping.zone_ids_for(self.request.user)
        return qs if ids is None else qs.filter(zone_id__in=ids)

    def _check(self, zone):
        ids = scoping.managed_zone_ids(self.request.user)
        if ids is not None and zone.pk not in ids:
            raise PermissionDenied("You do not manage this zone.")

    def perform_create(self, serializer):
        self._check(serializer.validated_data["zone"])
        schedule = serializer.save()
        from apps.notifications.services import schedule_changed

        schedule_changed(schedule)
        audit("schedule.created", actor=self.request.user, obj=schedule)

    def perform_update(self, serializer):
        self._check(serializer.instance.zone)
        schedule = serializer.save()
        from apps.notifications.services import schedule_changed

        schedule_changed(schedule)
        audit("schedule.updated", actor=self.request.user, obj=schedule)

    def perform_destroy(self, instance):
        self._check(instance.zone)
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        audit("schedule.deactivated", actor=self.request.user, obj=instance)


# ------------------------------------------------------------------ main bins / trucks
class MainBinRequestSerializer(serializers.ModelSerializer):
    main_bin_code = serializers.CharField(source="main_bin.code", read_only=True)
    collection_point_name = serializers.CharField(source="main_bin.collection_point.name", read_only=True)
    latitude = serializers.DecimalField(source="main_bin.latitude", max_digits=9, decimal_places=6, read_only=True)
    longitude = serializers.DecimalField(source="main_bin.longitude", max_digits=9, decimal_places=6, read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    vehicle_registration = serializers.CharField(source="vehicle.registration_number", read_only=True, default=None)
    driver_name = serializers.CharField(source="driver.display_name", read_only=True, default=None)
    destination_name = serializers.CharField(source="destination.name", read_only=True, default=None)
    current_weight_kg = serializers.DecimalField(source="main_bin.current_weight_kg", max_digits=8, decimal_places=2, read_only=True)
    current_fill_level = serializers.DecimalField(source="main_bin.fill_level_percent", max_digits=5, decimal_places=2, read_only=True)

    class Meta:
        model = MainBinCollectionRequest
        fields = [
            "id", "code", "main_bin", "main_bin_code", "collection_point_name", "latitude", "longitude", "zone", "zone_name",
            "waste_type", "status", "trigger", "priority", "weight_at_request_kg", "fill_level_at_request", "current_weight_kg",
            "current_fill_level", "requested_by", "truck_requested_at", "vehicle", "vehicle_registration", "driver", "driver_name",
            "assigned_at", "accepted_at", "departed_at", "picked_up_at", "pickup_weight_kg", "destination", "destination_name",
            "delivered_at", "delivered_weight_kg", "completed_at", "deadline", "is_delayed", "status_reason", "notes", "created_at",
        ]
        read_only_fields = fields


class _TruckSerializers:
    class Assign(serializers.Serializer):
        vehicle = serializers.PrimaryKeyRelatedField(queryset=Vehicle.objects.all())
        driver = serializers.PrimaryKeyRelatedField(queryset=User.objects.filter(role=Role.DRIVER))

    class Pickup(serializers.Serializer):
        pickup_weight_kg = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True, min_value=0)
        picked_up_at = serializers.DateTimeField(required=False, allow_null=True)
        client_event_id = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
        notes = serializers.CharField(required=False, allow_blank=True)

    class Deliver(serializers.Serializer):
        destination = serializers.PrimaryKeyRelatedField(queryset=DisposalFacility.objects.filter(is_active=True))
        delivered_weight_kg = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True, min_value=0)
        delivered_at = serializers.DateTimeField(required=False, allow_null=True)


T = _TruckSerializers
DRIVER = HasRole.of(Role.DRIVER)


class MainBinRequestViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = MainBinRequestSerializer
    filterset_fields = {"status": ["exact", "in"], "zone": ["exact"], "waste_type": ["exact"], "vehicle": ["exact"], "driver": ["exact"], "main_bin": ["exact"]}
    search_fields = ["code", "main_bin__code", "vehicle__registration_number"]
    ordering_fields = ["created_at", "status"]

    def get_queryset(self):
        qs = scoping.main_bin_requests(self.request.user)
        if self.request.query_params.get("open") in ("1", "true"):
            qs = qs.filter(status__in=MainBinCollectionRequest.OPEN_STATUSES + ("PICKED_UP",))
        return qs

    def _respond(self, mbr):
        mbr.refresh_from_db()
        return Response(self.get_serializer(mbr).data)

    @action(detail=True, methods=["post"], url_path="request-truck",
            permission_classes=[HasRole.of(Role.MAIN_BIN_MANAGER, *DISPATCH_ROLES)])
    def request_truck(self, request, pk=None):
        mbr = self.get_object()
        services.request_truck(mbr, request.user, request.data.get("notes", ""))
        return self._respond(mbr)

    @action(detail=True, methods=["post"], permission_classes=[HasRole.of(*DISPATCH_ROLES)])
    def assign(self, request, pk=None):
        mbr = self.get_object()
        s = T.Assign(data=request.data)
        s.is_valid(raise_exception=True)
        services.assign_truck(mbr, s.validated_data["vehicle"], s.validated_data["driver"], request.user)
        return self._respond(mbr)

    @action(detail=True, methods=["post"], permission_classes=[DRIVER])
    def accept(self, request, pk=None):
        mbr = self.get_object()
        services.driver_accept(mbr, request.user)
        return self._respond(mbr)

    @action(detail=True, methods=["post"], permission_classes=[DRIVER])
    def depart(self, request, pk=None):
        mbr = self.get_object()
        services.driver_depart(mbr, request.user)
        return self._respond(mbr)

    @action(detail=True, methods=["post"], permission_classes=[DRIVER])
    def pickup(self, request, pk=None):
        mbr = self.get_object()
        s = T.Pickup(data=request.data)
        s.is_valid(raise_exception=True)
        services.confirm_pickup(mbr, request.user, **{k: v for k, v in s.validated_data.items() if v not in (None, "")})
        return self._respond(mbr)

    @action(detail=True, methods=["post"], permission_classes=[DRIVER])
    def deliver(self, request, pk=None):
        mbr = self.get_object()
        s = T.Deliver(data=request.data)
        s.is_valid(raise_exception=True)
        services.confirm_delivery(mbr, request.user, **{k: v for k, v in s.validated_data.items() if v not in (None, "")})
        return self._respond(mbr)

    @action(detail=True, methods=["post"], permission_classes=[HasRole.of(*DISPATCH_ROLES, Role.MAIN_BIN_MANAGER)])
    def cancel(self, request, pk=None):
        mbr = self.get_object()
        s = A.Reason(data=request.data)
        s.is_valid(raise_exception=True)
        services.cancel_main_bin_request(mbr, request.user, s.validated_data["reason"])
        return self._respond(mbr)
