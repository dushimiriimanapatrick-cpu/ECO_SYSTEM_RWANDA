from django.utils import timezone
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.audit.services import audit
from apps.core import scoping
from apps.core.permissions import SUPERVISOR_ROLES, HasRole

from .models import Complaint


class ComplaintSerializer(serializers.ModelSerializer):
    submitted_by_name = serializers.CharField(source="submitted_by.display_name", read_only=True)
    household_name = serializers.CharField(source="household.name", read_only=True, default=None)
    bin_code = serializers.CharField(source="bin.code", read_only=True, default=None)
    assigned_to_name = serializers.CharField(source="assigned_to.display_name", read_only=True, default=None)

    class Meta:
        model = Complaint
        fields = ["id", "code", "kind", "subject", "description", "household", "household_name", "zone", "bin", "bin_code",
                  "submitted_by", "submitted_by_name", "status", "assigned_to", "assigned_to_name", "resolution",
                  "resolved_at", "created_at", "updated_at"]
        read_only_fields = ["code", "submitted_by", "status", "assigned_to", "resolution", "resolved_at", "zone"]

    def validate(self, attrs):
        user = self.context["request"].user
        household, bin_obj = attrs.get("household"), attrs.get("bin")
        if user.role == Role.HOUSEHOLD:
            allowed = scoping.households(user)
            if household is None:
                household = allowed.first()
                attrs["household"] = household
            if household is None or not allowed.filter(pk=household.pk).exists():
                raise serializers.ValidationError({"household": "You can only submit requests for your own household."})
        if bin_obj and not scoping.bins(user).filter(pk=bin_obj.pk).exists():
            raise serializers.ValidationError({"bin": "Unknown bin."})
        if household:
            attrs["zone"] = household.zone
        elif bin_obj:
            attrs["zone"] = bin_obj.zone
        return attrs


class ComplaintUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Complaint.Status.choices)
    resolution = serializers.CharField(required=False, allow_blank=True)
    assigned_to = serializers.IntegerField(required=False, allow_null=True)


class ComplaintViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = ComplaintSerializer
    filterset_fields = ["status", "kind", "zone", "household"]
    search_fields = ["code", "subject", "description"]

    def get_queryset(self):
        return scoping.complaints(self.request.user)

    def perform_create(self, serializer):
        complaint = serializer.save(submitted_by=self.request.user)
        from apps.notifications.services import complaint_submitted

        complaint_submitted(complaint)
        audit("complaint.submitted", actor=self.request.user, obj=complaint)

    @action(detail=True, methods=["post"], permission_classes=[HasRole.of(*SUPERVISOR_ROLES)])
    def update_status(self, request, pk=None):
        complaint = self.get_object()
        ids = scoping.managed_zone_ids(request.user)
        if ids is not None and complaint.zone_id not in ids:
            raise PermissionDenied("You do not manage this zone.")
        s = ComplaintUpdateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        complaint.status = s.validated_data["status"]
        if "resolution" in s.validated_data:
            complaint.resolution = s.validated_data["resolution"]
        if s.validated_data.get("assigned_to"):
            complaint.assigned_to = scoping.users(request.user).filter(pk=s.validated_data["assigned_to"]).first()
        complaint.resolved_at = timezone.now() if complaint.status in ("RESOLVED", "REJECTED") else None
        complaint.save()
        from apps.notifications.services import Cat, notify

        notify(complaint.submitted_by, f"Service request {complaint.get_status_display().lower()}",
               f"{complaint.code}: {complaint.subject}. {complaint.resolution}".strip(), Cat.COMPLAINT,
               dedupe_key=f"complaint-status:{complaint.pk}:{complaint.status}")
        audit("complaint.status_changed", actor=request.user, obj=complaint, changes={"status": complaint.status})
        return Response(ComplaintSerializer(complaint, context={"request": request}).data)
