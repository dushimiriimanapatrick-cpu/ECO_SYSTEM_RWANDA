from django.db import transaction
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Role, User
from apps.audit.services import audit
from apps.bins.services import provision_household_bins
from apps.core import scoping
from apps.zones.fields import VillageField, ZoneField
from apps.core.permissions import SUPERVISOR_ROLES, HasRole, IsAdminRole, ReadScopedWriteRoles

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
    # Creating a household = handing over its bin(s): the bins and the household's sign-in account are
    # created together (households cannot sign up by themselves).
    bin_perishable = serializers.BooleanField(write_only=True, required=False, default=False)
    bin_non_perishable = serializers.BooleanField(write_only=True, required=False, default=False)
    account_username = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=150)
    account_password = serializers.CharField(write_only=True, required=False, allow_blank=True, style={"input_type": "password"})
    primary_user = serializers.PrimaryKeyRelatedField(
        write_only=True, required=False, allow_null=True,
        queryset=User.objects.filter(role=Role.HOUSEHOLD),
    )
    has_account = serializers.SerializerMethodField()
    account_username_display = serializers.SerializerMethodField()
    bin_types = serializers.SerializerMethodField()

    class Meta:
        model = Household
        fields = ["id", "code", "name", "representative_name", "contact_number", "email", "zone", "zone_name", "village",
                  "village_name", "province", "district", "sector", "cell", "location_path", "address_line", "latitude",
                  "longitude", "registration_date", "status", "bin_perishable", "bin_non_perishable", "account_username",
                  "account_password", "primary_user", "has_account", "account_username_display", "bin_types", "created_at"]
        read_only_fields = ["code", "registration_date"]
        # Only the essentials are needed at creation; contact, village, address and GPS can be filled in later.
        extra_kwargs = {"contact_number": {"required": False, "allow_blank": True}}

    def _member(self, obj):
        return next((m for m in obj.members.all() if m.is_active), None)

    def get_has_account(self, obj):
        return self._member(obj) is not None

    def get_account_username_display(self, obj):
        m = self._member(obj)
        return m.user.username if m else None

    def get_bin_types(self, obj):
        from apps.bins.models import WasteType

        return [WasteType(t).label for t in sorted({b.waste_type for b in obj.bins.all() if b.is_active})]

    def get_location_path(self, obj):
        return obj.village.full_path if obj.village_id else ""

    def validate(self, attrs):
        lat, lng = attrs.get("latitude"), attrs.get("longitude")
        if (lat is None) != (lng is None):
            raise serializers.ValidationError("Provide both latitude and longitude, or neither.")
        if lat is not None and not (-3.0 <= float(lat) <= -1.0 and 28.8 <= float(lng) <= 31.0):
            # Rwanda bounding box; expansion to other countries can relax this check.
            raise serializers.ValidationError({"latitude": "Coordinates are outside Rwanda."})
        request = self.context.get("request")
        actor = getattr(request, "user", None)
        zone = attrs.get("zone")
        if actor is not None and zone is not None and not actor.is_monitor_role:
            if zone.id not in (scoping.zone_ids_for(actor) or []):
                raise serializers.ValidationError({"zone": "You can only manage households in your own zones."})
        if self.instance is None:
            self._validate_new(attrs)
        return attrs

    def _validate_new(self, attrs):
        from django.contrib.auth.password_validation import validate_password

        if not (attrs.get("bin_perishable") or attrs.get("bin_non_perishable")):
            raise serializers.ValidationError({"bin_perishable": "Give the household at least one bin: perishable, non-perishable or both."})
        username = (attrs.get("account_username") or "").strip()
        if attrs.get("primary_user") is None:
            if not username:
                raise serializers.ValidationError({"account_username": "Create the household's sign-in account (username and password)."})
            if User.objects.filter(username__iexact=username).exists():
                raise serializers.ValidationError({"account_username": "This username is already taken."})
            if not attrs.get("account_password"):
                raise serializers.ValidationError({"account_password": "Set a first password for the household's account."})
            try:
                validate_password(attrs["account_password"])
            except Exception as exc:  # django ValidationError -> DRF error on the field
                raise serializers.ValidationError({"account_password": list(getattr(exc, "messages", [str(exc)]))})
        attrs["account_username"] = username

    @transaction.atomic
    def create(self, validated):
        from apps.bins.models import WasteType
        from apps.iot.services import ensure_virtual_sensors

        actor = getattr(self.context.get("request"), "user", None)
        waste_types = [t for t, wanted in ((WasteType.PERISHABLE, validated.pop("bin_perishable", False)),
                                           (WasteType.NON_PERISHABLE, validated.pop("bin_non_perishable", False))) if wanted]
        username = validated.pop("account_username", "")
        password = validated.pop("account_password", "")
        primary_user = validated.pop("primary_user", None)
        household = Household.objects.create(**validated)
        if primary_user is None:
            first, _, last = (household.representative_name or household.name).partition(" ")
            primary_user = User(username=username, role=Role.HOUSEHOLD, first_name=first[:150], last_name=last[:150],
                                email=household.email or "", phone_number=household.contact_number or "")
            primary_user.set_password(password)
            primary_user.must_change_password = True  # the household chooses its own password at first sign-in
            primary_user.save()
            audit("user.created", actor=actor, obj=primary_user, changes={"role": Role.HOUSEHOLD, "household": household.code})
        HouseholdMember.objects.create(household=household, user=primary_user, is_primary=True)
        registration.link_existing(primary_user, household, actor)
        ensure_virtual_sensors(provision_household_bins(household, actor=actor, waste_types=waste_types), actor=actor)
        return household

    def update(self, instance, validated):
        for name in ("bin_perishable", "bin_non_perishable", "account_username", "account_password", "primary_user"):
            validated.pop(name, None)
        if "zone" in validated and validated["zone"] != instance.zone:
            from apps.collections.models import CollectionRequest

            if CollectionRequest.objects.filter(household=instance, status__in=CollectionRequest.OPEN_STATUSES).exists():
                raise serializers.ValidationError({"zone": "Close open collection requests before moving the household."})
            instance.bins.filter(is_active=True).update(zone=validated["zone"])
        return super().update(instance, validated)


class HouseholdViewSet(viewsets.ModelViewSet):
    serializer_class = HouseholdSerializer
    permission_classes = [ReadScopedWriteRoles]
    write_roles = (Role.SUPER_ADMIN, Role.ADMIN, Role.ZONE_MANAGER)  # zone managers: their own zones (checked in the serializer)
    filterset_fields = ["zone", "status", "village"]
    search_fields = ["name", "code", "representative_name", "contact_number", "address_line"]
    ordering_fields = ["name", "registration_date", "code"]
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self):
        return scoping.households(self.request.user).prefetch_related("members__user", "bins")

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

    @action(detail=True, methods=["post"], url_path="provision-bins")
    def provision_bins(self, request, pk=None):
        """Give the household a bin: ``waste_type`` PERISHABLE, NON_PERISHABLE or empty for both."""
        from apps.bins.api import BinSerializer
        from apps.bins.models import WasteType
        from apps.iot.services import ensure_virtual_sensors

        wanted = request.data.get("waste_type") or ""
        if wanted and wanted not in WasteType.values:
            return Response({"waste_type": ["Choose PERISHABLE or NON_PERISHABLE."]}, status=status.HTTP_400_BAD_REQUEST)
        bins = provision_household_bins(self.get_object(), actor=request.user, waste_types=[wanted] if wanted else None)
        ensure_virtual_sensors(bins, actor=request.user)
        return Response(BinSerializer(bins, many=True, context={"request": request}).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="create-account")
    def create_account(self, request, pk=None):
        """Create the sign-in account of an existing household that has none yet."""
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError

        hh = self.get_object()
        if hh.members.filter(is_active=True).exists():
            return Response({"detail": "This household already has a sign-in account."}, status=status.HTTP_400_BAD_REQUEST)
        username = (request.data.get("username") or "").strip()
        password = request.data.get("password") or ""
        if not username:
            return Response({"username": ["Enter a username."]}, status=status.HTTP_400_BAD_REQUEST)
        if User.objects.filter(username__iexact=username).exists():
            return Response({"username": ["This username is already taken."]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            return Response({"password": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            first, _, last = (hh.representative_name or hh.name).partition(" ")
            user = User(username=username, role=Role.HOUSEHOLD, first_name=first[:150], last_name=last[:150],
                        email=hh.email or "", phone_number=hh.contact_number or "", must_change_password=True)
            user.set_password(password)
            user.save()
            HouseholdMember.objects.create(household=hh, user=user, is_primary=True)
            registration.link_existing(user, hh, request.user)
        audit("user.created", actor=request.user, obj=user, changes={"role": Role.HOUSEHOLD, "household": hh.code})
        return Response({"detail": f"Account '{username}' created for {hh.name}. They must change the password at first sign-in."},
                        status=status.HTTP_201_CREATED)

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
    bin_perishable = serializers.BooleanField(required=False, default=True)
    bin_non_perishable = serializers.BooleanField(required=False, default=True)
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
