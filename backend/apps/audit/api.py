from rest_framework import serializers, viewsets

from apps.core.permissions import IsAdminRole

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = ["id", "actor", "actor_label", "action", "object_type", "object_id", "object_repr", "changes", "ip_address", "created_at"]


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AuditLogSerializer
    permission_classes = [IsAdminRole]
    queryset = AuditLog.objects.all()
    filterset_fields = {"action": ["exact", "startswith"], "actor": ["exact"], "object_type": ["exact"], "created_at": ["gte", "lte"]}
    search_fields = ["action", "actor_label", "object_repr"]
