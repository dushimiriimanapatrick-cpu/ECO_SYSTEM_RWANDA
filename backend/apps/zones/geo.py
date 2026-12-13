"""Point-in-zone lookup on the zones' GeoJSON boundaries (no GIS library needed)."""


def _in_ring(lng, lat, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def _in_polygon(lng, lat, rings):
    return bool(rings) and _in_ring(lng, lat, rings[0]) and not any(_in_ring(lng, lat, hole) for hole in rings[1:])


def contains(geometry, lat, lng):
    """True when (lat, lng) lies inside a GeoJSON Polygon / MultiPolygon (or a Feature holding one)."""
    if not isinstance(geometry, dict):
        return False
    if geometry.get("type") == "Feature":
        geometry = geometry.get("geometry") or {}
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    lat, lng = float(lat), float(lng)
    try:
        if kind == "Polygon":
            return _in_polygon(lng, lat, coords)
        if kind == "MultiPolygon":
            return any(_in_polygon(lng, lat, poly) for poly in coords)
    except (TypeError, IndexError, ValueError):
        return False
    return False


def zone_for(lat=None, lng=None, village=None):
    """Active zone covering a GPS point (zone boundary) or a village (zone sectors); None when unknown."""
    from .models import Zone

    zones = Zone.objects.filter(status=Zone.Status.ACTIVE)
    if lat is not None and lng is not None:
        for z in zones.exclude(boundary_geojson__isnull=True):
            if contains(z.boundary_geojson, lat, lng):
                return z
    if village is not None:
        return zones.filter(sectors=village.cell.sector_id).first()
    return None
