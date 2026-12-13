from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.audit.services import audit
from apps.core import scoping
from apps.core.permissions import IsAdminRole, ReadScopedWriteAdmin

from .models import Zone, ZoneAssignment

ROLE_MATCH = {"ZONE_MANAGER": "ZONE_MANAGER", "WASTE_COLLECTOR": "WASTE_COLLECTOR", "MAIN_BIN_MANAGER": "MAIN_BIN_MANAGER"}


class ZoneAssignmentSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.display_name", read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True)

    class Meta:
        model = ZoneAssignment
        fields = ["id", "zone", "zone_name", "user", "user_name", "assignment_role", "is_active", "created_at", "ended_at"]
        read_only_fields = ["is_active", "created_at", "ended_at"]

    def validate(self, attrs):
        user, role = attrs["user"], attrs["assignment_role"]
        if user.role != ROLE_MATCH[role]:
            raise serializers.ValidationError({"user": f"User role {user.role} cannot be assigned as {role}."})
        if not user.is_active:
            raise serializers.ValidationError({"user": "User is suspended."})
        if ZoneAssignment.objects.filter(zone=attrs["zone"], user=user, assignment_role=role, is_active=True).exists():
            raise serializers.ValidationError("This assignment already exists.")
        return attrs


class ZoneSerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(source="district.name", read_only=True, default=None)
    household_count = serializers.IntegerField(read_only=True)
    bin_count = serializers.IntegerField(read_only=True)
    managers = serializers.SerializerMethodField()
    effective_monthly_fee = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Zone
        fields = ["id", "code", "name", "description", "district", "district_name", "sectors", "center_latitude",
                  "center_longitude", "boundary_geojson", "status", "monthly_fee", "effective_monthly_fee",
                  "household_count", "bin_count", "managers", "created_at"]
        read_only_fields = ["code"]

    def get_managers(self, zone):
        return [{"id": u.id, "name": u.display_name} for u in zone.active_users("ZONE_MANAGER")]

    def validate_boundary_geojson(self, value):
        if value in (None, ""):
            return None
        if not isinstance(value, dict) or value.get("type") not in {"Polygon", "MultiPolygon"} or "coordinates" not in value:
            raise serializers.ValidationError("Must be a GeoJSON Polygon or MultiPolygon geometry.")
        return value

    def validate_monthly_fee(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("The fee cannot be negative.")
        return value


class ZoneViewSet(viewsets.ModelViewSet):
    serializer_class = ZoneSerializer
    permission_classes = [ReadScopedWriteAdmin]
    filterset_fields = ["status", "district"]
    search_fields = ["name", "code", "description"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]  # deactivate instead of delete

    def get_queryset(self):
        from django.db.models import Count, Q

        return scoping.zones(self.request.user).select_related("district").annotate(
            household_count=Count("households", filter=Q(households__status="ACTIVE"), distinct=True),
            bin_count=Count("bins", filter=Q(bins__is_active=True), distinct=True),
        )

    def perform_create(self, serializer):
        zone = serializer.save()
        audit("zone.created", actor=self.request.user, obj=zone)

    def perform_update(self, serializer):
        zone = serializer.save()
        audit("zone.updated", actor=self.request.user, obj=zone, changes=serializer.validated_data)

    @action(detail=True)
    def households(self, request, pk=None):
        from apps.households.api import HouseholdSerializer

        zone = self.get_object()
        qs = scoping.households(request.user).filter(zone=zone)
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(HouseholdSerializer(page, many=True, context={"request": request}).data)

    @action(detail=True)
    def collectors(self, request, pk=None):
        zone = self.get_object()
        users = zone.active_users("WASTE_COLLECTOR")
        return Response([{"id": u.id, "name": u.display_name, "phone_number": u.phone_number, "username": u.username} for u in users])

    @action(detail=True)
    def staff(self, request, pk=None):
        zone = self.get_object()
        qs = zone.assignments.filter(is_active=True).select_related("user")
        return Response(ZoneAssignmentSerializer(qs, many=True).data)


class ZoneAssignmentViewSet(viewsets.ModelViewSet):
    serializer_class = ZoneAssignmentSerializer
    permission_classes = [IsAdminRole]
    filterset_fields = ["zone", "user", "assignment_role", "is_active"]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        return ZoneAssignment.objects.select_related("zone", "user")

    def perform_create(self, serializer):
        assignment = serializer.save(assigned_by=self.request.user)
        audit("zone.assignment_created", actor=self.request.user, obj=assignment)
        if assignment.assignment_role == ZoneAssignment.AssignmentRole.WASTE_COLLECTOR:
            from apps.collections.automation import assign_pending

            assign_pending(assignment.zone)  # requests that were waiting for a collector go out now

    @action(detail=True, methods=["post"])
    def end(self, request, pk=None):
        assignment = self.get_object()
        if not assignment.is_active:
            return Response({"detail": "Already ended."}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            assignment.is_active = False
            assignment.ended_at = timezone.now()
            assignment.save(update_fields=["is_active", "ended_at", "updated_at"])
            released = 0
            if assignment.assignment_role == ZoneAssignment.AssignmentRole.WASTE_COLLECTOR:
                from apps.bins.models import Bin

                released = Bin.objects.filter(zone=assignment.zone, assigned_collector=assignment.user).update(assigned_collector=None)
        audit("zone.assignment_ended", actor=request.user, obj=assignment, changes={"bins_released": released})
        return Response(ZoneAssignmentSerializer(assignment).data)

