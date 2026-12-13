"""Serializer fields that look up zones / villages lazily (usable from apps that load before zones)."""
from rest_framework import serializers


class ZoneField(serializers.PrimaryKeyRelatedField):
    def __init__(self, active_only=False, **kwargs):
        self.active_only = active_only
        super().__init__(**kwargs)

    def get_queryset(self):
        from .models import Zone

        qs = Zone.objects.all()
        return qs.filter(status=Zone.Status.ACTIVE) if self.active_only else qs


class VillageField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self):
        from apps.locations.models import Village

        return Village.objects.all()
