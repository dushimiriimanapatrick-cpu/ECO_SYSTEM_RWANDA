from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Role, User
from apps.audit.services import audit
from apps.bins.services import provision_household_bins
from apps.core import scoping
from apps.zones.fields import VillageField, ZoneField
from apps.core.permissions import SUPERVISOR_ROLES, HasRole, IsAdminRole, ReadScopedWriteAdmin

from . import registration
from .models import Household, HouseholdMember, HouseholdRegistration


class HouseholdMemberSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.display_name", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = HouseholdMember
        fields = ["id", "household", "user", "user_name", "username", "is_primary", "relationship", "is_active"]

    def validate_user(self, user):
        if user.role != Role.HOUSEHOLD:
            raise serializers.ValidationError("Only HOUSEHOLD accounts can be linked to a household.")
        return user


class HouseholdSerializer(serializers.ModelSerializer):
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    location_path = serializers.SerializerMethodField()
    province = serializers.CharField(source="province.name", read_only=True, default=None)
    district = serializers.CharField(source="district.name", read_only=True, default=None)
    sector = serializers.CharField(source="sector.name", read_only=True, default=None)
    cell = serializers.CharField(source="cell.name", read_only=True, default=None)
    village_name = serializers.CharField(source="village.name", read_only=True, default=None)
    provision_bins = serializers.BooleanField(write_only=True, required=False, default=True)
    primary_user = serializers.PrimaryKeyRelatedField(
        write_only=True, required=False, allow_null=True,
        queryset=User.objects.filter(role=Role.HOUSEHOLD),
    )

    class Meta:
        model = Household
        fields = ["id", "code", "name", "representative_name", "contact_number", "email", "zone", "zone_name", "village",
                  "village_name", "province", "district", "sector", "cell", "location_path", "address_line", "latitude",
                  "longitude", "registration_date", "status", "provision_bins", "primary_user", "created_at"]
        read_only_fields = ["code", "registration_date"]

    def get_location_path(self, obj):
        return obj.village.full_path if obj.village_id else ""

    def validate(self, attrs):
        lat, lng = attrs.get("latitude"), attrs.get("longitude")
        if (lat is None) != (lng is None):
            raise serializers.ValidationError("Provide both latitude and longitude, or neither.")
        if lat is not None and not (-3.0 <= float(lat) <= -1.0 and 28.8 <= float(lng) <= 31.0):
            # Rwanda bounding box; expansion to other countries can relax this check.
            raise serializers.ValidationError({"latitude": "Coordinates are outside Rwanda."})
        return attrs

    def create(self, validated):
        provision = validated.pop("provision_bins", True)
        primary_user = validated.pop("primary_user", None)
        household = Household.objects.create(**validated)
        if primary_user:
            HouseholdMember.objects.create(household=household, user=primary_user, is_primary=True)
            registration.link_existing(primary_user, household, getattr(self.context.get("request"), "user", None))
        if provision:
            from apps.iot.services import ensure_virtual_sensors

            actor = getattr(self.context.get("request"), "user", None)
            ensure_virtual_sensors(provision_household_bins(household, actor=actor), actor=actor)
        return household

    def update(self, instance, validated):
        validated.pop("provision_bins", None)
        validated.pop("primary_user", None)
        if "zone" in validated and validated["zone"] != instance.zone:
            from apps.collections.models import CollectionRequest

            if CollectionRequest.objects.filter(household=instance, status__in=CollectionRequest.OPEN_STATUSES).exists():
                raise serializers.ValidationError({"zone": "Close open collection requests before moving the household."})
            instance.bins.filter(is_active=True).update(zone=validated["zone"])
        return super().update(instance, validated)


class HouseholdViewSet(viewsets.ModelViewSet):
    serializer_class = HouseholdSerializer
    permission_classes = [ReadScopedWriteAdmin]
    filterset_fields = ["zone", "status", "village"]
    search_fields = ["name", "code", "representative_name", "contact_number", "address_line"]
    ordering_fields = ["name", "registration_date", "code"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        return scoping.households(self.request.user)

    def perform_create(self, serializer):
        hh = serializer.save(registered_by=self.request.user)
        audit("household.registered", actor=self.request.user, obj=hh)

    def perform_update(self, serializer):
        hh = serializer.save()
        audit("household.updated", actor=self.request.user, obj=hh, changes=serializer.validated_data)

    @action(detail=True)
    def bins(self, request, pk=None):
        from apps.bins.api import BinSerializer

        household = self.get_object()
        qs = scoping.bins(request.user).filter(household=household, is_active=True)
        return Response(BinSerializer(qs, many=True, context={"request": request}).data)

    @action(detail=True, methods=["post"], permission_classes=[IsAdminRole], url_path="provision-bins")
    def provision_bins(self, request, pk=None):
        from apps.bins.api import BinSerializer

        bins = provision_household_bins(self.get_object(), actor=request.user)
        from apps.iot.services import ensure_virtual_sensors

        ensure_virtual_sensors(bins, actor=request.user)
        return Response(BinSerializer(bins, many=True, context={"request": request}).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], permission_classes=[IsAdminRole], url_path="assign-collector")
    def assign_collector(self, request, pk=None):
        """Make one collector responsible for all active bins of this household (``collector`` empty = none)."""
        from apps.bins.api import set_bin_collector, validate_collector

        hh = self.get_object()
        collector_id = request.data.get("collector") or None
        collector = User.objects.filter(pk=collector_id).first() if collector_id else None
        if collector_id and collector is None:
            return Response({"collector": ["Unknown user."]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_collector(collector, zone=hh.zone)
            bins = list(hh.bins.filter(is_active=True))
            assigned = set_bin_collector(bins, collector, request.user)
        except serializers.ValidationError as exc:
            return Response({"collector": exc.detail}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"updated": len(bins), "requests_assigned": assigned,
                         "collector": collector.display_name if collector else None})

    @action(detail=True, methods=["post"], permission_classes=[IsAdminRole])
    def deactivate(self, request, pk=None):
        hh = self.get_object()
        hh.status = Household.Status.INACTIVE
        hh.save(update_fields=["status", "updated_at"])
        audit("household.deactivated", actor=request.user, obj=hh)
        return Response(HouseholdSerializer(hh, context={"request": request}).data)

    @action(detail=True, methods=["post"], permission_classes=[IsAdminRole])
    def activate(self, request, pk=None):
        hh = self.get_object()
        hh.status = Household.Status.ACTIVE
        hh.save(update_fields=["status", "updated_at"])
        audit("household.activated", actor=request.user, obj=hh)
        return Response(HouseholdSerializer(hh, context={"request": request}).data)


class HouseholdMemberViewSet(viewsets.ModelViewSet):
    serializer_class = HouseholdMemberSerializer
    permission_classes = [IsAdminRole]
    queryset = HouseholdMember.objects.select_related("household", "user")
    filterset_fields = ["household", "user", "is_active"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def perform_create(self, serializer):
        member = serializer.save()
        audit("household.member_linked", actor=self.request.user, obj=member)
        registration.link_existing(member.user, member.household, self.request.user)


# ------------------------------------------------------------------ registrations from the mobile app
class HouseholdRegistrationSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True, default=None)
    village_name = serializers.CharField(source="village.name", read_only=True, default=None)
    household_code = serializers.CharField(source="household.code", read_only=True, default=None)
    reviewed_by_name = serializers.CharField(source="reviewed_by.display_name", read_only=True, default=None)
    has_location = serializers.SerializerMethodField()

    class Meta:
        model = HouseholdRegistration
        fields = ["id", "code", "status", "user", "username", "household_name", "representative_name", "contact_number", "email",
                  "zone", "zone_name", "village", "village_name", "address_line", "latitude", "longitude", "has_location", "notes",
                  "household", "household_code", "reviewed_by", "reviewed_by_name", "reviewed_at", "rejection_reason",
                  "submitted_at", "created_at"]
        read_only_fields = fields

    def get_has_location(self, obj):
        return obj.latitude is not None


class ApproveRegistrationSerializer(serializers.Serializer):
    household_name = serializers.CharField(required=False, max_length=150)
    representative_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    contact_number = serializers.CharField(required=False, allow_blank=True, max_length=20)
    email = serializers.EmailField(required=False, allow_blank=True)
    zone = ZoneField(required=False, allow_null=True)
    village = VillageField(required=False, allow_null=True)
    address_line = serializers.CharField(required=False, allow_blank=True, max_length=255)
    latitude = serializers.DecimalField(required=False, allow_null=True, max_digits=9, decimal_places=6)
    longitude = serializers.DecimalField(required=False, allow_null=True, max_digits=9, decimal_places=6)
    provision_bins = serializers.BooleanField(required=False, default=True)
    collector = serializers.PrimaryKeyRelatedField(required=False, allow_null=True, queryset=User.objects.all(),
                                                   help_text="Optional collector responsible for the new bins")


class HouseholdRegistrationViewSet(viewsets.ReadOnlyModelViewSet):
    """Households that signed up in the app. Admins approve (creates household + bins) or reject them."""

    serializer_class = HouseholdRegistrationSerializer
    permission_classes = [HasRole.of(*SUPERVISOR_ROLES)]
    filterset_fields = ["status", "zone"]
    search_fields = ["code", "household_name", "representative_name", "contact_number", "user__username", "address_line"]
    ordering_fields = ["created_at", "submitted_at"]

    def get_queryset(self):
        from django.db.models import Q

        user = self.request.user
        qs = HouseholdRegistration.objects.select_related("user", "zone", "village", "household", "reviewed_by")
        if user.is_monitor_role:
            return qs
        return qs.filter(Q(zone_id__in=scoping.zone_ids_for(user)))  # zone managers: their zones (read only)

    @action(detail=True, methods=["post", "patch"], permission_classes=[IsAdminRole])
    def approve(self, request, pk=None):
        reg = self.get_object()
        s = ApproveRegistrationSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        household = registration.approve(reg, request.user, data=dict(s.validated_data), request=request)
        reg.refresh_from_db()
        return Response({**HouseholdRegistrationSerializer(reg).data,
                         "detail": f"{household.name} ({household.code}) created with {household.bins.filter(is_active=True).count()} bins."})

    @action(detail=True, methods=["post"], permission_classes=[IsAdminRole])
    def reject(self, request, pk=None):
        reg = registration.reject(self.get_object(), request.user, request.data.get("reason", ""))
        return Response({**HouseholdRegistrationSerializer(reg).data, "detail": "Registration rejected; the household was told why."})
