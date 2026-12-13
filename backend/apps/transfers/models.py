from django.conf import settings
from django.db import models

from apps.bins.models import WasteType
from apps.core.codes import CodedModel
from apps.core.models import TimeStampedModel


class WasteTransfer(CodedModel, TimeStampedModel):
    """Ledger 2 of 4: waste moved from a household bin collection into a main bin.

    A transfer never adds to "total waste generated/collected" – that figure comes only
    from CollectionRecord. Transfers are reconciled against collections (prompt §11).
    """

    CODE_PREFIX = "WT"

    collection_record = models.OneToOneField(
        "waste_collections.CollectionRecord", on_delete=models.PROTECT, related_name="transfer"
    )
    source_bin = models.ForeignKey("bins.Bin", on_delete=models.PROTECT, related_name="outgoing_transfers")
    destination_main_bin = models.ForeignKey("bins.Bin", on_delete=models.PROTECT, related_name="incoming_transfers")
    collector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="waste_transfers")
    zone = models.ForeignKey("zones.Zone", on_delete=models.PROTECT, related_name="waste_transfers")
    waste_type = models.CharField(max_length=15, choices=WasteType.choices, db_index=True)
    weight_kg = models.DecimalField(max_digits=8, decimal_places=2)
    transferred_at = models.DateTimeField(db_index=True)
    synced_at = models.DateTimeField(auto_now_add=True)
    client_event_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    qr_verified = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    truck_request = models.ForeignKey(
        "waste_collections.MainBinCollectionRequest", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="included_transfers", help_text="Truck pickup that later removed this waste from the main bin",
    )

    class Meta:
        ordering = ["-transferred_at"]
        indexes = [models.Index(fields=["destination_main_bin", "transferred_at"])]

    def __str__(self):
        return f"{self.code}: {self.weight_kg} kg -> {self.destination_main_bin.code}"
