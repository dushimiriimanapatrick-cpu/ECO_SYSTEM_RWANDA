from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from apps.zones.fields import ZoneField

from .models import ADMIN_ROLES, Role, User, UserProfile


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProfile
        fields = ["national_id", "address", "preferred_language", "location_sharing_enabled",
                  "receive_email_notifications", "receive_push_notifications"]


ZONE_ROLES = {Role.WASTE_COLLECTOR: "WASTE_COLLECTOR", Role.ZONE_MANAGER: "ZONE_MANAGER", Role.MAIN_BIN_MANAGER: "MAIN_BIN_MANAGER"}


class UserSerializer(serializers.ModelSerializer):
    profile = UserProfileSerializer(required=False)
    full_name = serializers.CharField(source="display_name", read_only=True)
    password = serializers.CharField(write_only=True, required=False, style={"input_type": "password"})
    zone = ZoneField(write_only=True, required=False, allow_null=True,
                     help_text="Working zone (location) of a collector / zone manager / main bin manager; more zones via Zone assignment")
    zone_names = serializers.SerializerMethodField()
    # HOUSEHOLD accounts only: the bin(s) handed over with the account (at least one).
    bin_perishable = serializers.BooleanField(write_only=True, required=False, default=True)
    bin_non_perishable = serializers.BooleanField(write_only=True, required=False, default=True)

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "full_name", "phone_number", "role",
                  "is_active", "suspended_reason", "must_change_password", "last_login", "date_joined", "profile", "password",
                  "zone", "zone_names", "bin_perishable", "bin_non_perishable"]
        read_only_fields = ["last_login", "date_joined"]

    def get_zone_names(self, obj):
        if obj.role not in ZONE_ROLES:
            return None
        return ", ".join(a.zone.name for a in obj.zone_assignments.all() if a.is_active) or None

    def validate_role(self, role):
        actor = self.context["request"].user
        if role in ADMIN_ROLES and not actor.is_super_admin:
            raise serializers.ValidationError("Only a Super Admin can create or promote administrators.")
        if role == Role.SUPER_ADMIN and not actor.is_super_admin:
            raise serializers.ValidationError("Not allowed.")
        return role

    def validate(self, attrs):
        if self.instance is None and not attrs.get("password"):
            raise serializers.ValidationError({"password": "Password is required for new users."})
        if self.instance is None and attrs.get("role") == Role.WASTE_COLLECTOR and not attrs.get("zone"):
            raise serializers.ValidationError({"zone": "A waste collector needs a working zone (location)."})
        if self.instance is None and attrs.get("role") == Role.HOUSEHOLD and not attrs.get("zone"):
            raise serializers.ValidationError({"zone": "Choose the household's zone: its bin(s) are created with the account."})
        if self.instance is None and attrs.get("role") == Role.HOUSEHOLD and not (
                attrs.get("bin_perishable", True) or attrs.get("bin_non_perishable", True)):
            raise serializers.ValidationError({"bin_perishable": "Give the household at least one bin: perishable, non-perishable or both."})
        if attrs.get("password"):
            validate_password(attrs["password"])
        return attrs

    def create(self, validated):
        from apps.zones.models import ZoneAssignment

        profile = validated.pop("profile", None)
        password = validated.pop("password")
        zone = validated.pop("zone", None)
        bins = {"bin_perishable": validated.pop("bin_perishable", True), "bin_non_perishable": validated.pop("bin_non_perishable", True)}
        user = User(**validated)
        user.set_password(password)
        user.must_change_password = True
        user.save()
        if zone is not None and user.role in ZONE_ROLES:
            ZoneAssignment.objects.create(zone=zone, user=user, assignment_role=ZONE_ROLES[user.role],
                                          assigned_by=getattr(self.context.get("request"), "user", None))
            if user.role == Role.WASTE_COLLECTOR:
                from apps.collections.automation import assign_pending

                assign_pending(zone)
        if profile:
            UserProfile.objects.filter(user=user).update(**profile)
        if user.role == Role.HOUSEHOLD and zone is not None:
            # A household account gets its household and both bins immediately (nothing left to assign by hand).
            from apps.households import registration

            actor = getattr(self.context.get("request"), "user", None)
            reg = registration.submit(user, {"zone": zone}, actor=actor, notify_staff=False)
            self.household = registration.approve(reg, actor, data=bins, request=self.context.get("request"))
        return user

    def update(self, instance, validated):
        validated.pop("bin_perishable", None)
        validated.pop("bin_non_perishable", None)
        validated.pop("zone", None)  # change zones with Zone assignment (keeps the history)
        profile = validated.pop("profile", None)
        password = validated.pop("password", None)
        for k, v in validated.items():
            setattr(instance, k, v)
        if password:
            instance.set_password(password)
        instance.save()
        if profile:
            UserProfile.objects.filter(user=instance).update(**profile)
        return instance


class MeSerializer(serializers.ModelSerializer):
    """Current user + what the apps need for role-based navigation."""

    profile = UserProfileSerializer()
    full_name = serializers.CharField(source="display_name", read_only=True)
    zones = serializers.SerializerMethodField()
    households = serializers.SerializerMethodField()
    vehicle = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "full_name", "phone_number", "role",
                  "must_change_password", "profile", "zones", "households", "vehicle"]
        read_only_fields = ["username", "role", "must_change_password"]

    def get_zones(self, user):
        from apps.core.scoping import zones

        if user.is_monitor_role:
            return []
        return [{"id": z.id, "code": z.code, "name": z.name} for z in zones(user)]

    def get_households(self, user):
        return [
            {"id": m.household.id, "code": m.household.code, "name": m.household.name, "is_primary": m.is_primary}
            for m in user.household_memberships.filter(is_active=True).select_related("household")
        ]

    def get_vehicle(self, user):
        if user.role != Role.DRIVER:
            return None
        a = user.vehicle_assignments.filter(is_active=True).select_related("vehicle").first()
        if not a:
            return None
        v = a.vehicle
        return {"id": v.id, "code": v.code, "registration_number": v.registration_number, "capacity_kg": str(v.capacity_kg), "status": v.status}

    def update(self, instance, validated):
        profile = validated.pop("profile", None)
        for k in ("email", "first_name", "last_name", "phone_number"):
            if k in validated:
                setattr(instance, k, validated[k])
        instance.save()
        if profile:
            if profile.get("location_sharing_enabled") and instance.role not in (Role.WASTE_COLLECTOR, Role.DRIVER):
                profile.pop("location_sharing_enabled")
            UserProfile.objects.filter(user=instance).update(**profile)
        instance.refresh_from_db()
        return instance


class LoginSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = MeSerializer(self.user, context=self.context).data
        return data


class RegisterSerializer(serializers.ModelSerializer):
    """Public self-registration: a HOUSEHOLD account + a PENDING household registration.

    The account sees no household data until an administrator approves the registration
    (which creates the household and its bins). Home details are optional for older app versions.
    """

    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    household_name = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=150)
    zone = ZoneField(active_only=True, write_only=True, required=False, allow_null=True)
    address_line = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=255)
    latitude = serializers.DecimalField(write_only=True, required=False, allow_null=True, max_digits=9, decimal_places=6)
    longitude = serializers.DecimalField(write_only=True, required=False, allow_null=True, max_digits=9, decimal_places=6)
    notes = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=1000)

    HOME_FIELDS = ("household_name", "zone", "address_line", "latitude", "longitude", "notes")

    class Meta:
        model = User
        fields = ["username", "email", "first_name", "last_name", "phone_number", "password",
                  "household_name", "zone", "address_line", "latitude", "longitude", "notes"]

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        from apps.households.registration import validate_location

        validate_location(attrs.get("latitude"), attrs.get("longitude"))
        return attrs

    def create(self, validated):
        from django.db import transaction

        from apps.households.registration import submit

        password = validated.pop("password")
        home = {k: validated.pop(k) for k in self.HOME_FIELDS if k in validated}
        with transaction.atomic():
            user = User(**validated, role=Role.HOUSEHOLD)
            user.set_password(password)
            user.save()
            self.registration = submit(user, home, notify_staff=False)
        return user


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField()
    new_password = serializers.CharField()

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError({"current_password": "Incorrect password."})
        validate_password(attrs["new_password"], user)
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    """Either ``email`` + ``code`` (6-digit code from the e-mail, used by the app) or ``uid`` + ``token`` (link)."""

    email = serializers.EmailField(required=False)
    code = serializers.CharField(required=False, max_length=12)
    uid = serializers.CharField(required=False)
    token = serializers.CharField(required=False)
    new_password = serializers.CharField()

    def validate(self, attrs):
        if not ((attrs.get("email") and attrs.get("code")) or (attrs.get("uid") and attrs.get("token"))):
            raise serializers.ValidationError("Give the e-mail address and the code you received.")
        return attrs


class LocationUpdateSerializer(serializers.Serializer):
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-180, max_value=180)
