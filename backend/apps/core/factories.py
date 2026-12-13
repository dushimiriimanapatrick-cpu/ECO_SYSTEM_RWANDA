"""Object builders used by the test-suite and the demo seed command (fictional data only)."""
from decimal import Decimal
from itertools import count

from django.utils import timezone

from apps.accounts.models import Role, User
from apps.bins.models import Bin, MainCollectionPoint, WasteType
from apps.bins.services import provision_household_bins
from apps.households.models import Household, HouseholdMember
from apps.iot.models import IoTDevice
from apps.locations.models import Cell, District, Province, Sector, Village
from apps.vehicles.models import DisposalFacility, DriverProfile, Vehicle, VehicleAssignment
from apps.zones.models import Zone, ZoneAssignment

_seq = count(1)
DEFAULT_PASSWORD = "EcoSmart#2026"


def user(role, username=None, password=DEFAULT_PASSWORD, **extra):
    n = next(_seq)
    username = username or f"{role.lower()}_{n}"
    u = User.objects.create_user(username=username, password=password, role=role,
                                 first_name=extra.pop("first_name", role.title().replace("_", " ")),
                                 last_name=extra.pop("last_name", str(n)), **extra)
    return u


def village(province="Kigali City", district="Gasabo", sector="Kimironko", cell="Bibare", village_name="Imena"):
    p, _ = Province.objects.get_or_create(name=province)
    d, _ = District.objects.get_or_create(province=p, name=district)
    s, _ = Sector.objects.get_or_create(district=d, name=sector)
    c, _ = Cell.objects.get_or_create(sector=s, name=cell)
    v, _ = Village.objects.get_or_create(cell=c, name=village_name)
    return v


def zone(name=None, district=None, **extra):
    return Zone.objects.create(name=name or f"Zone {next(_seq)}", district=district, **extra)


def assign(user_obj, zone_obj, role):
    return ZoneAssignment.objects.create(zone=zone_obj, user=user_obj, assignment_role=role)


def household(zone_obj, name=None, village_obj=None, with_user=True, **extra):
    n = next(_seq)
    hh = Household.objects.create(
        name=name or f"Household {n}", representative_name=f"Representative {n}", contact_number=f"+25078800{n:04d}",
        zone=zone_obj, village=village_obj, latitude=extra.pop("latitude", Decimal("-1.9441")),
        longitude=extra.pop("longitude", Decimal("30.1270")), **extra,
    )
    if with_user:
        u = user(Role.HOUSEHOLD)
        HouseholdMember.objects.create(household=hh, user=u, is_primary=True)
    return hh


def household_with_bins(zone_obj, **extra):
    hh = household(zone_obj, **extra)
    perishable, non_perishable = provision_household_bins(hh)
    return hh, perishable, non_perishable


def collection_point(zone_obj, manager=None, name=None):
    return MainCollectionPoint.objects.create(
        name=name or f"Collection point {next(_seq)}", zone=zone_obj, manager=manager,
        latitude=Decimal("-1.9500"), longitude=Decimal("30.1300"),
    )


def main_bin(point, waste_type=WasteType.PERISHABLE, max_weight_kg="500", height_cm="150"):
    return Bin.objects.create(
        category=Bin.Category.MAIN, waste_type=waste_type, zone=point.zone, collection_point=point,
        max_weight_kg=Decimal(max_weight_kg), height_cm=Decimal(height_cm),
        latitude=point.latitude, longitude=point.longitude, installed_at=timezone.localdate(),
    )


def device(bin_obj, device_id=None, mode=IoTDevice.Mode.SIMULATED):
    return IoTDevice.objects.create(
        device_id=device_id or f"ESP32-{next(_seq):03d}", name=f"Node for {bin_obj.code}", bin=bin_obj, mode=mode,
        device_type=IoTDevice.DeviceType.MAIN_BIN_NODE if bin_obj.category == "MAIN" else IoTDevice.DeviceType.HOUSEHOLD_BIN_NODE,
    )


def vehicle_with_driver(zone_obj=None, capacity="3000"):
    n = next(_seq)
    v = Vehicle.objects.create(registration_number=f"RAD {n:03d} A", capacity_kg=Decimal(capacity), home_zone=zone_obj)
    driver = user(Role.DRIVER)
    DriverProfile.objects.create(user=driver, license_number=f"LIC-{n:05d}")
    VehicleAssignment.objects.create(vehicle=v, driver=driver, starts_at=timezone.now())
    return v, driver


def facility(name=None):
    return DisposalFacility.objects.create(name=name or f"Facility {next(_seq)}", facility_type=DisposalFacility.FacilityType.TRANSFER_STATION)


def telemetry(device_obj, fill_level=None, distance_cm=None, weight_kg=None, timestamp=None, message_id=None, **extra):
    bin_obj = device_obj.bin
    payload = {
        "device_id": device_obj.device_id, "bin_id": bin_obj.code, "zone_id": bin_obj.zone.code,
        "waste_type": bin_obj.waste_type, "battery_percentage": 90, "device_status": "ONLINE",
        "timestamp": (timestamp or timezone.now()).isoformat(), "message_id": message_id or f"m-{next(_seq)}",
    }
    if fill_level is not None:
        payload["fill_level"] = fill_level
    if distance_cm is not None:
        payload["distance_cm"] = distance_cm
    if weight_kg is not None:
        payload["weight_kg"] = weight_kg
    payload.update(extra)
    return payload
