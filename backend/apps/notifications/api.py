from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import services
from .models import DeviceToken, Notification


class NotificationSerializer(serializers.ModelSerializer):
    related_bin_code = serializers.CharField(source="related_bin.code", read_only=True, default=None)
    related_collection_request_code = serializers.CharField(source="related_collection_request.code", read_only=True, default=None)
    related_main_bin_request_code = serializers.CharField(source="related_main_bin_request.code", read_only=True, default=None)

    class Meta:
        model = Notification
        fields = ["id", "title", "message", "category", "severity", "related_bin", "related_bin_code",
                  "related_collection_request", "related_collection_request_code", "related_main_bin_request",
                  "related_main_bin_request_code", "related_device", "is_read", "read_at", "push_status", "created_at"]
        read_only_fields = fields


class DeviceTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceToken
        fields = ["token", "platform"]


class NotificationViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = NotificationSerializer
    filterset_fields = ["is_read", "category", "severity"]

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user).select_related(
            "related_bin", "related_collection_request", "related_main_bin_request"
        )

    @action(detail=True, methods=["post"])
    def read(self, request, pk=None):
        n = self.get_object()
        services.mark_read(n)
        return Response(self.get_serializer(n).data)

    @action(detail=False, methods=["post"], url_path="read-all")
    def read_all(self, request):
        updated = self.get_queryset().filter(is_read=False).update(is_read=True, read_at=timezone.now())
        return Response({"updated": updated})

    @action(detail=False, url_path="unread-count")
    def unread_count(self, request):
        return Response({"unread": services.unread_count(request.user)})

    @action(detail=False, methods=["post"], url_path="register-device", serializer_class=DeviceTokenSerializer)
    def register_device(self, request):
        s = DeviceTokenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        DeviceToken.objects.update_or_create(
            token=s.validated_data["token"],
            defaults={"user": request.user, "platform": s.validated_data.get("platform", "ANDROID"), "is_active": True},
        )
        return Response({"registered": True}, status=status.HTTP_201_CREATED)
