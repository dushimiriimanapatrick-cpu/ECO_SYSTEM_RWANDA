from rest_framework import serializers, viewsets

from apps.core.permissions import ReadScopedWriteAdmin

from .models import Cell, District, Province, Sector, Village


def _serializer(model_cls, parent=None):
    fields = ["id", "name", "code", "is_active"] + ([parent] if parent else [])
    meta = type("Meta", (), {"model": model_cls, "fields": fields})
    return type(f"{model_cls.__name__}Serializer", (serializers.ModelSerializer,), {"Meta": meta})


def _viewset(model_cls, parent=None):
    attrs = {
        "queryset": model_cls.objects.all(),
        "serializer_class": _serializer(model_cls, parent),
        "permission_classes": [ReadScopedWriteAdmin],
        "search_fields": ["name", "code"],
        "filterset_fields": [parent, "is_active"] if parent else ["is_active"],
        "pagination_class": None,
    }
    return type(f"{model_cls.__name__}ViewSet", (viewsets.ModelViewSet,), attrs)


ProvinceViewSet = _viewset(Province)
DistrictViewSet = _viewset(District, "province")
SectorViewSet = _viewset(Sector, "district")
CellViewSet = _viewset(Cell, "sector")
VillageViewSet = _viewset(Village, "cell")
