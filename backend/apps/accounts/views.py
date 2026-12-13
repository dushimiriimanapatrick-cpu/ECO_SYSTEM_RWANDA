from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.utils import timezone
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers as _s
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.audit.services import audit
from apps.core import scoping
from apps.core.permissions import HasRole, IsAdminRole
from apps.zones.fields import ZoneField

from .models import ADMIN_ROLES, Role, User
from .serializers import (
    ChangePasswordSerializer, LocationUpdateSerializer, LoginSerializer, MeSerializer,
    PasswordResetConfirmSerializer, PasswordResetRequestSerializer, RegisterSerializer, UserSerializer,
)


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request, *args, **kwargs):
        username = str(request.data.get("username", ""))[:150]
        try:
            response = super().post(request, *args, **kwargs)
        except Exception:
            audit("auth.login_failed", actor_label=username)
            raise
        audit("auth.login", actor=User.objects.filter(username=username).first(), actor_label=username)
        return response


@extend_schema(request=inline_serializer("Logout", {"refresh": _s.CharField(), "fcm_token": _s.CharField(required=False)}), responses={205: None}, tags=["auth"])
class LogoutView(APIView):
    def post(self, request):
        refresh = request.data.get("refresh")
        if not refresh:
            return Response({"detail": "refresh token required"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            RefreshToken(refresh).blacklist()
        except TokenError:
            return Response({"detail": "invalid token"}, status=status.HTTP_400_BAD_REQUEST)
        request.user.push_tokens.filter(token=request.data.get("fcm_token", "")).update(is_active=False)
        audit("auth.logout", actor=request.user)
        return Response(status=status.HTTP_205_RESET_CONTENT)


class RegisterView(generics.CreateAPIView):
    permission_classes = [AllowAny]
    serializer_class = RegisterSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    SIGNUP_CLOSED = ("Households cannot create an account themselves. Your account is created by the zone manager or "
                     "administrator when your bin is delivered; they give you your username and first password.")

    def post(self, request, *args, **kwargs):
        # Self sign-up is closed: households are created with their bin(s) and account in Household management.
        return Response({"detail": self.SIGNUP_CLOSED}, status=status.HTTP_403_FORBIDDEN)

    def perform_create(self, serializer):
        from apps.notifications import services as notify

        from apps.households.registration import auto_approve

        user = serializer.save()
        audit("auth.self_registered", actor=user)
        reg = serializer.registration
        self.household = auto_approve(reg)  # bins are issued at once when the zone is known
        if self.household is None:
            notify.household_registration_submitted(reg)

    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        hh = getattr(self, "household", None)
        if hh is not None:
            codes = ", ".join(hh.bins.filter(is_active=True).values_list("code", flat=True))
            response.data["registration_status"] = "APPROVED"
            response.data["household_code"] = hh.code
            response.data["detail"] = (f"Account created. Your household {hh.code} is registered and your bins are ready: {codes}. "
                                       "Sign in to see them.")
        else:
            response.data["registration_status"] = "PENDING"
            response.data["detail"] = ("Account created. Choose your zone or wait for an administrator to confirm your home; "
                                       "your bins are created then.")
        return response


@extend_schema(responses=OpenApiTypes.OBJECT, tags=["auth"])
class RegisterOptionsView(APIView):
    """Public list of service zones for the registration form."""

    permission_classes = [AllowAny]

    def get(self, request):
        from apps.zones.models import Zone

        zones = Zone.objects.filter(status=Zone.Status.ACTIVE).select_related("district").order_by("name")
        return Response({"zones": [{"id": z.id, "name": z.name, "district": z.district.name if z.district_id else None} for z in zones]})


@extend_schema(responses=OpenApiTypes.OBJECT, tags=["auth"])
class MyRegistrationView(APIView):
    """The signed-in household's registration: status, and correcting / resubmitting it."""

    permission_classes = [HasRole.of(Role.HOUSEHOLD)]

    def get(self, request):
        from apps.households.registration import status_for

        return Response({"registration": status_for(request.user)})

    def patch(self, request):
        from apps.households.registration import status_for, submit

        s = MyRegistrationSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        submit(request.user, s.validated_data)
        return Response({"registration": status_for(request.user)})

    post = patch


class MyRegistrationSerializer(_s.Serializer):
    household_name = _s.CharField(required=False, allow_blank=True, max_length=150)
    representative_name = _s.CharField(required=False, allow_blank=True, max_length=150)
    contact_number = _s.CharField(required=False, allow_blank=True, max_length=20)
    zone = ZoneField(active_only=True, required=False, allow_null=True)
    address_line = _s.CharField(required=False, allow_blank=True, max_length=255)
    latitude = _s.DecimalField(required=False, allow_null=True, max_digits=9, decimal_places=6)
    longitude = _s.DecimalField(required=False, allow_null=True, max_digits=9, decimal_places=6)
    notes = _s.CharField(required=False, allow_blank=True, max_length=1000)


class ProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = MeSerializer

    def get_object(self):
        return self.request.user


@extend_schema(request=ChangePasswordSerializer, responses=OpenApiTypes.OBJECT, tags=["auth"])
class ChangePasswordView(APIView):
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["new_password"])
        request.user.must_change_password = False
        request.user.save()
        audit("auth.password_changed", actor=request.user)
        return Response({"detail": "Password changed."})


@extend_schema(request=PasswordResetRequestSerializer, responses=OpenApiTypes.OBJECT, tags=["auth"])
class PasswordResetRequestView(APIView):
    """E-mails a 6-digit reset code. Always answers 200 so the endpoint cannot be used to discover e-mail addresses."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        from .password_reset import issue_code, users_for_email

        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        for user in users_for_email(serializer.validated_data["email"]):
            sent = issue_code(user)
            audit("auth.password_reset_requested", actor=user, changes={"email_sent": sent})
        return Response({
            "detail": "If the e-mail is registered, a reset code has been sent. Check your inbox (and spam folder).",
            "code_length": 6, "expires_minutes": settings.PASSWORD_RESET_CODE_MINUTES,
        })


@extend_schema(request=PasswordResetConfirmSerializer, responses=OpenApiTypes.OBJECT, tags=["auth"])
class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError

        from .password_reset import check_code

        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        entry = None
        if data.get("code"):
            try:
                user, entry = check_code(data["email"], data["code"])
            except ValueError as exc:
                return Response({"detail": str(exc), "code": ["Invalid or expired code."]}, status=status.HTTP_400_BAD_REQUEST)
        else:
            try:
                user = User.objects.get(pk=force_str(urlsafe_base64_decode(data["uid"])))
            except (User.DoesNotExist, ValueError, TypeError, OverflowError):
                return Response({"detail": "Invalid reset link."}, status=status.HTTP_400_BAD_REQUEST)
            if not default_token_generator.check_token(user, data["token"]):
                return Response({"detail": "Invalid or expired token."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(data["new_password"], user)
        except DjangoValidationError as exc:
            return Response({"detail": " ".join(exc.messages), "new_password": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(data["new_password"])
        user.must_change_password = False
        user.save()
        if entry is not None:
            entry.used_at = timezone.now()
            entry.save(update_fields=["used_at", "updated_at"])
        audit("auth.password_reset", actor=user)
        return Response({"detail": "Password has been reset. You can sign in now.", "username": user.username})


@extend_schema(request=LocationUpdateSerializer, responses=OpenApiTypes.OBJECT, tags=["auth"])
class LocationView(APIView):
    """Collectors/drivers who opted in may share their location (prompt §18 consent rule)."""

    permission_classes = [HasRole.of(Role.WASTE_COLLECTOR, Role.DRIVER)]

    def post(self, request):
        profile = request.user.profile
        if not profile.location_sharing_enabled:
            return Response({"detail": "Location sharing is disabled in your profile."}, status=status.HTTP_403_FORBIDDEN)
        serializer = LocationUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile.last_known_latitude = serializer.validated_data["latitude"]
        profile.last_known_longitude = serializer.validated_data["longitude"]
        profile.last_location_at = timezone.now()
        profile.save(update_fields=["last_known_latitude", "last_known_longitude", "last_location_at", "updated_at"])
        if request.user.role == Role.DRIVER:
            vehicle = request.user.vehicle_assignments.filter(is_active=True).select_related("vehicle").first()
            if vehicle:
                v = vehicle.vehicle
                v.last_latitude, v.last_longitude, v.last_location_at = profile.last_known_latitude, profile.last_known_longitude, profile.last_location_at
                v.save(update_fields=["last_latitude", "last_longitude", "last_location_at", "updated_at"])
        return Response({"detail": "Location updated."})


class UserViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                  mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """User administration. No hard delete: use suspend/activate."""

    serializer_class = UserSerializer
    filterset_fields = ["role", "is_active"]
    search_fields = ["username", "first_name", "last_name", "email", "phone_number"]
    ordering_fields = ["username", "date_joined", "last_login"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [IsAuthenticated()]
        return [IsAdminRole()]

    def get_queryset(self):
        qs = scoping.users(self.request.user).prefetch_related("zone_assignments__zone")
        zone = self.request.query_params.get("zone")
        if zone and zone.isdigit():  # staff working in a zone (e.g. collectors for a household of that zone)
            qs = qs.filter(zone_assignments__zone_id=int(zone), zone_assignments__is_active=True).distinct()
        return qs

    def _guard_target(self, target):
        actor = self.request.user
        if target.role in ADMIN_ROLES and not actor.is_super_admin:
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("Only a Super Admin can manage administrators.")

    def perform_create(self, serializer):
        from django.db import transaction

        with transaction.atomic():  # household accounts: user + household + bins, all or nothing
            user = serializer.save()
        audit("user.created", actor=self.request.user, obj=user, changes={"role": user.role})

    def perform_update(self, serializer):
        self._guard_target(serializer.instance)
        user = serializer.save()
        audit("user.updated", actor=self.request.user, obj=user, changes={k: v for k, v in serializer.validated_data.items() if k != "password"})

    @action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        target = self.get_object()
        self._guard_target(target)
        if target == request.user:
            return Response({"detail": "You cannot suspend yourself."}, status=status.HTTP_400_BAD_REQUEST)
        target.is_active = False
        target.suspended_reason = request.data.get("reason", "")[:255]
        target.save(update_fields=["is_active", "suspended_reason"])
        audit("user.suspended", actor=request.user, obj=target, changes={"reason": target.suspended_reason})
        return Response(UserSerializer(target, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        target = self.get_object()
        self._guard_target(target)
        target.is_active = True
        target.suspended_reason = ""
        target.save(update_fields=["is_active", "suspended_reason"])
        audit("user.activated", actor=request.user, obj=target)
        return Response(UserSerializer(target, context={"request": request}).data)
