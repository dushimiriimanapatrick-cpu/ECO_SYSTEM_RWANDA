from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import audit
from apps.core.permissions import IsAdminRole

from .models import SystemSetting, convert_setting

# Admins may tune operational thresholds; everything else is Super Admin only (prompt §4).
ADMIN_EDITABLE_CATEGORIES = {"thresholds", "collections", "validation", "billing"}


class SystemSettingSerializer(serializers.ModelSerializer):
    typed_value = serializers.SerializerMethodField()

    class Meta:
        model = SystemSetting
        fields = ["id", "key", "value", "typed_value", "value_type", "category", "description", "updated_at"]
        read_only_fields = ["key", "value_type", "category", "description", "updated_at"]

    def get_typed_value(self, obj):
        return str(obj.typed_value())

    def validate(self, attrs):
        value = attrs.get("value")
        try:
            typed = convert_setting(value, self.instance.value_type)
        except Exception:
            raise serializers.ValidationError({"value": f"Must be a valid {self.instance.get_value_type_display()}."})
        key = self.instance.key
        if key.startswith("bin.threshold.") and not (0 <= typed <= 100):
            raise serializers.ValidationError({"value": "Thresholds must be between 0 and 100."})
        if key.startswith("bin.threshold."):
            from .models import get_setting

            order = ["bin.threshold.empty", "bin.threshold.filling", "bin.threshold.almost_full", "bin.threshold.full"]
            values = {k: (typed if k == key else get_setting(k)) for k in order}
            if not all(values[order[i]] < values[order[i + 1]] for i in range(len(order) - 1)):
                raise serializers.ValidationError({"value": "Thresholds must increase: empty < filling < almost full < full."})
        if isinstance(typed, int) and not isinstance(typed, bool) and typed < 0:
            raise serializers.ValidationError({"value": "Must not be negative."})
        return attrs


class SystemSettingViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = SystemSettingSerializer
    permission_classes = [IsAdminRole]
    queryset = SystemSetting.objects.all()
    filterset_fields = ["category"]
    pagination_class = None

    def perform_update(self, serializer):
        if not self.request.user.is_super_admin and serializer.instance.category not in ADMIN_EDITABLE_CATEGORIES:
            raise PermissionDenied("Only a Super Admin can change this setting.")
        old = serializer.instance.value
        setting = serializer.save(updated_by=self.request.user)
        audit("setting.updated", actor=self.request.user, obj=setting, changes={"key": setting.key, "old": old, "new": setting.value})


@extend_schema(responses=OpenApiTypes.OBJECT, tags=["system"])
class HealthView(APIView):
    """Unauthenticated liveness probe; the mobile app uses it for "Test connection"."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        return Response({"status": "ok", "service": "ECOSMART RWANDA", "time": timezone.now()})
