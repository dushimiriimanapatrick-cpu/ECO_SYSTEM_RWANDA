from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.audit.services import audit
from apps.core import scoping
from apps.core.permissions import IsAdminRole, ReadScopedWriteAdmin

from .models import DisposalFacility, DriverProfile, Vehicle, VehicleAssignment


class VehicleSerializer(serializers.ModelSerializer):
    home_zone_name = serializers.CharField(source="home_zone.name", read_only=True, default=None)
    current_driver = serializers.SerializerMethodField()
    committed_load_kg = serializers.SerializerMethodField()

    class Meta:
        model = Vehicle
        fields = ["id", "code", "registration_number", "vehicle_type", "capacity_kg", "status", "home_zone", "home_zone_name",
                  "gps_device_id", "last_latitude", "last_longitude", "last_location_at", "last_maintenance_date",
                  "next_maintenance_date", "maintenance_notes", "is_active", "current_driver", "committed_load_kg"]
        read_only_fields = ["code", "last_latitude", "last_longitude", "last_location_at"]

    def get_current_driver(self, obj):
        d = obj.current_driver
        return {"id": d.id, "name": d.display_name, "phone_number": d.phone_number} if d else None

    def get_committed_load_kg(self, obj):
        from apps.collections.services import vehicle_committed_load

        return vehicle_committed_load(obj)


class DriverSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="user.display_name", read_only=True)
    phone_number = serializers.CharField(source="user.phone_number", read_only=True)
    email = serializers.CharField(source="user.email", read_only=True)
    account_active = serializers.BooleanField(source="user.is_active", read_only=True)
    vehicle = serializers.SerializerMethodField()

    class Meta:
        model = DriverProfile
        fields = ["id", "user", "name", "phone_number", "email", "account_active", "license_number", "license_expiry", "is_available", "vehicle"]

    def get_vehicle(self, obj):
        v = obj.current_vehicle
        return {"id": v.id, "registration_number": v.registration_number} if v else None

    def validate_user(self, user):
        if user.role != Role.DRIVER:
            raise serializers.ValidationError("User must have the DRIVER role.")
        return user


class VehicleAssignmentSerializer(serializers.ModelSerializer):
    vehicle_registration = serializers.CharField(source="vehicle.registration_number", read_only=True)
    driver_name = serializers.CharField(source="driver.display_name", read_only=True)

    class Meta:
        model = VehicleAssignment
        fields = ["id", "vehicle", "vehicle_registration", "driver", "driver_name", "starts_at", "ends_at", "is_active"]
        read_only_fields = ["starts_at", "ends_at", "is_active"]

    def validate_driver(self, driver):
        if driver.role != Role.DRIVER or not driver.is_active:
            raise serializers.ValidationError("Select an active driver.")
        return driver


class DisposalFacilitySerializer(serializers.ModelSerializer):
    class Meta:
        model = DisposalFacility
        fields = ["id", "code", "name", "facility_type", "accepts_perishable", "accepts_non_perishable", "address_line", "latitude", "longitude", "is_active"]
        read_only_fields = ["code"]


class VehicleViewSet(viewsets.ModelViewSet):
    serializer_class = VehicleSerializer
    permission_classes = [ReadScopedWriteAdmin]
    filterset_fields = ["status", "vehicle_type", "home_zone", "is_active"]
    search_fields = ["registration_number", "code"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        return scoping.vehicles(self.request.user)

    def perform_create(self, serializer):
        audit("vehicle.registered", actor=self.request.user, obj=serializer.save())

    def perform_update(self, serializer):
        audit("vehicle.updated", actor=self.request.user, obj=serializer.save(), changes=serializer.validated_data)

    @action(detail=True)
    def history(self, request, pk=None):
        from apps.collections.api import MainBinRequestSerializer

        qs = scoping.main_bin_requests(request.user).filter(vehicle=self.get_object())
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(MainBinRequestSerializer(page, many=True, context={"request": request}).data)


class DriverViewSet(viewsets.ModelViewSet):
    serializer_class = DriverSerializer
    permission_classes = [ReadScopedWriteAdmin]
    filterset_fields = ["is_available"]
    search_fields = ["user__first_name", "user__last_name", "license_number"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        qs = DriverProfile.objects.select_related("user")
        user = self.request.user
        if user.is_monitor_role:
            return qs
        if user.role == Role.DRIVER:
            return qs.filter(user=user)
        return qs.none()

    def perform_create(self, serializer):
        audit("driver.registered", actor=self.request.user, obj=serializer.save())


class VehicleAssignmentViewSet(viewsets.ModelViewSet):
    serializer_class = VehicleAssignmentSerializer
    permission_classes = [IsAdminRole]
    queryset = VehicleAssignment.objects.select_related("vehicle", "driver")
    filterset_fields = ["vehicle", "driver", "is_active"]
    http_method_names = ["get", "post", "head", "options"]

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        vehicle, driver = s.validated_data["vehicle"], s.validated_data["driver"]
        now = timezone.now()
        with transaction.atomic():
            # one active assignment per vehicle and per driver: close previous ones
            VehicleAssignment.objects.filter(is_active=True, vehicle=vehicle).update(is_active=False, ends_at=now)
            VehicleAssignment.objects.filter(is_active=True, driver=driver).update(is_active=False, ends_at=now)
            assignment = VehicleAssignment.objects.create(vehicle=vehicle, driver=driver, starts_at=now, assigned_by=request.user)
        audit("vehicle.driver_assigned", actor=request.user, obj=assignment)
        from apps.collections.services import dispatch_waiting_trucks

        dispatch_waiting_trucks()  # full main bins waiting for a truck can be served now
        return Response(self.get_serializer(assignment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def end(self, request, pk=None):
        a = self.get_object()
        a.is_active = False
        a.ends_at = timezone.now()
        a.save(update_fields=["is_active", "ends_at", "updated_at"])
        audit("vehicle.assignment_ended", actor=request.user, obj=a)
        return Response(self.get_serializer(a).data)


class DisposalFacilityViewSet(viewsets.ModelViewSet):
    serializer_class = DisposalFacilitySerializer
    permission_classes = [ReadScopedWriteAdmin]
    queryset = DisposalFacility.objects.all()
    filterset_fields = ["facility_type", "is_active"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

