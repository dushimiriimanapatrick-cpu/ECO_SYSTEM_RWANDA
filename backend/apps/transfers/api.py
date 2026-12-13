from rest_framework import mixins, serializers, status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.bins.models import Bin
from apps.collections.models import CollectionRequest
from apps.core import scoping
from apps.core.permissions import ReadScopedWriteRoles

from . import services
from .models import WasteTransfer


class WasteTransferSerializer(serializers.ModelSerializer):
    request_code = serializers.CharField(source="collection_record.request.code", read_only=True)
    source_bin_code = serializers.CharField(source="source_bin.code", read_only=True)
    destination_code = serializers.CharField(source="destination_main_bin.code", read_only=True)
    collector_name = serializers.CharField(source="collector.display_name", read_only=True)
    zone_name = serializers.CharField(source="zone.name", read_only=True)
    truck_request_code = serializers.CharField(source="truck_request.code", read_only=True, default=None)

    class Meta:
        model = WasteTransfer
        fields = ["id", "code", "collection_record", "request_code", "source_bin", "source_bin_code", "destination_main_bin",
                  "destination_code", "collector", "collector_name", "zone", "zone_name", "waste_type", "weight_kg",
                  "transferred_at", "synced_at", "qr_verified", "notes", "truck_request", "truck_request_code"]
        read_only_fields = fields


class TransferCreateSerializer(serializers.Serializer):
    collection_request = serializers.PrimaryKeyRelatedField(queryset=CollectionRequest.objects.all())
    destination_main_bin = serializers.PrimaryKeyRelatedField(queryset=Bin.objects.filter(category="MAIN", is_active=True))
    weight_kg = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True, min_value=0)
    transferred_at = serializers.DateTimeField(required=False, allow_null=True)
    client_event_id = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)
    qr_code = serializers.CharField(max_length=40, required=False, allow_null=True, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class WasteTransferViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    permission_classes = [ReadScopedWriteRoles]
    write_roles = (Role.WASTE_COLLECTOR,)
    filterset_fields = {"zone": ["exact"], "waste_type": ["exact"], "collector": ["exact"], "destination_main_bin": ["exact"], "transferred_at": ["gte", "lte"]}
    search_fields = ["code", "source_bin__code", "destination_main_bin__code"]

    def get_serializer_class(self):
        return TransferCreateSerializer if self.action == "create" else WasteTransferSerializer

    def get_queryset(self):
        return scoping.transfers(self.request.user)

    def create(self, request, *args, **kwargs):
        s = TransferCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        if not scoping.collection_requests(request.user).filter(pk=data["collection_request"].pk).exists():
            raise PermissionDenied("This collection request is not assigned to you.")
        transfer = services.record_transfer(
            data["collection_request"], data["destination_main_bin"], request.user, weight_kg=data.get("weight_kg"),
            transferred_at=data.get("transferred_at"), client_event_id=data.get("client_event_id") or None,
            qr_code=data.get("qr_code") or None, notes=data.get("notes", ""),
        )
        return Response(WasteTransferSerializer(transfer).data, status=status.HTTP_201_CREATED)
