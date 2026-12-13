"""Role-based data scoping (object-level RBAC).

Every API viewset and dashboard view builds its queryset through these functions,
so a user can never list or fetch objects outside their authorisation, regardless
of what the client sends. ``None`` from ``zone_ids_for`` means "all zones".
"""
from django.db.models import Q

from apps.accounts.models import Role


def zone_ids_for(user):
    from apps.collections.models import MainBinCollectionRequest
    from apps.households.models import HouseholdMember
    from apps.zones.models import ZoneAssignment

    if not user.is_authenticated:
        return []
    if user.is_monitor_role:
        return None
    if user.role in (Role.ZONE_MANAGER, Role.WASTE_COLLECTOR, Role.MAIN_BIN_MANAGER):
        return list(ZoneAssignment.objects.filter(user=user, is_active=True).values_list("zone_id", flat=True).distinct())
    if user.role == Role.HOUSEHOLD:
        return list(HouseholdMember.objects.filter(user=user, is_active=True).values_list("household__zone_id", flat=True).distinct())
    if user.role == Role.DRIVER:
        return list(MainBinCollectionRequest.objects.filter(driver=user).values_list("zone_id", flat=True).distinct())
    return []


def managed_zone_ids(user):
    """Zones the user may *manage* (zone managers: their zones; monitors: all)."""
    from apps.zones.models import ZoneAssignment

    if user.is_monitor_role:
        return None
    if user.role == Role.ZONE_MANAGER:
        return list(ZoneAssignment.objects.filter(user=user, is_active=True, assignment_role="ZONE_MANAGER").values_list("zone_id", flat=True))
    return []


def _by_zone(qs, user, field="zone_id"):
    ids = zone_ids_for(user)
    return qs if ids is None else qs.filter(**{f"{field}__in": ids})


def zones(user):
    from apps.zones.models import Zone

    ids = zone_ids_for(user)
    qs = Zone.objects.all()
    return qs if ids is None else qs.filter(id__in=ids)


def households(user):
    from apps.households.models import Household

    qs = Household.objects.select_related("zone", "village__cell__sector__district__province")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user)
    if user.role == Role.WASTE_COLLECTOR:
        # households of their tasks + households whose bins they are responsible for
        return qs.filter(Q(collection_requests__assigned_collector=user) | Q(bins__assigned_collector=user)).distinct()
    if user.role == Role.HOUSEHOLD:
        return qs.filter(members__user=user, members__is_active=True)
    return qs.none()


def main_bin_ids_managed_by(user):
    from apps.bins.models import Bin

    zone_ids = [z for z in (zone_ids_for(user) or [])]
    return Bin.objects.filter(category="MAIN").filter(
        Q(collection_point__manager=user) | Q(zone_id__in=zone_ids)
    ).values_list("id", flat=True)


def bins(user):
    from apps.bins.models import Bin

    qs = Bin.objects.select_related("zone", "household", "collection_point", "iot_device")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user)
    if user.role == Role.WASTE_COLLECTOR:
        # household bins of their tasks + main bins of their zones (transfer destinations)
        zone_ids = zone_ids_for(user)
        return qs.filter(
            Q(collection_requests__assigned_collector=user) | Q(assigned_collector=user) | Q(category="MAIN", zone_id__in=zone_ids)
        ).distinct()
    if user.role == Role.MAIN_BIN_MANAGER:
        return qs.filter(id__in=list(main_bin_ids_managed_by(user)))
    if user.role == Role.DRIVER:
        return qs.filter(category="MAIN", truck_requests__driver=user).distinct()
    if user.role == Role.HOUSEHOLD:
        return qs.filter(household__members__user=user, household__members__is_active=True)
    return qs.none()


def collection_points(user):
    from apps.bins.models import MainCollectionPoint

    qs = MainCollectionPoint.objects.select_related("zone", "manager")
    if user.is_monitor_role:
        return qs
    if user.role == Role.MAIN_BIN_MANAGER:
        return qs.filter(Q(manager=user) | Q(zone_id__in=zone_ids_for(user) or [])).distinct()
    if user.role in (Role.ZONE_MANAGER, Role.WASTE_COLLECTOR):
        return _by_zone(qs, user)
    if user.role == Role.DRIVER:
        return qs.filter(bins__truck_requests__driver=user).distinct()
    return qs.none()


def devices(user):
    from apps.iot.models import IoTDevice

    qs = IoTDevice.objects.select_related("bin__zone")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user, "bin__zone_id")
    if user.role == Role.MAIN_BIN_MANAGER:
        return qs.filter(bin_id__in=list(main_bin_ids_managed_by(user)))
    return qs.none()


def readings(user):
    from apps.iot.models import SensorReading

    return SensorReading.objects.filter(bin__in=bins(user)).select_related("device", "bin")


def collection_requests(user):
    from apps.collections.models import CollectionRequest

    qs = CollectionRequest.objects.select_related("bin", "household", "zone", "assigned_collector")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user)
    if user.role == Role.WASTE_COLLECTOR:
        return qs.filter(assigned_collector=user)
    if user.role == Role.HOUSEHOLD:
        return qs.filter(household__members__user=user, household__members__is_active=True)
    return qs.none()


def collection_records(user):
    from apps.collections.models import CollectionRecord

    qs = CollectionRecord.objects.select_related("request", "bin", "household", "zone", "collector")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user)
    if user.role == Role.WASTE_COLLECTOR:
        return qs.filter(collector=user)
    if user.role == Role.HOUSEHOLD:
        return qs.filter(household__members__user=user, household__members__is_active=True)
    return qs.none()


def main_bin_requests(user):
    from apps.collections.models import MainBinCollectionRequest

    qs = MainBinCollectionRequest.objects.select_related("main_bin__collection_point", "zone", "vehicle", "driver", "destination")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user)
    if user.role == Role.MAIN_BIN_MANAGER:
        return qs.filter(main_bin_id__in=list(main_bin_ids_managed_by(user)))
    if user.role == Role.DRIVER:
        return qs.filter(driver=user)
    return qs.none()


def transfers(user):
    from apps.transfers.models import WasteTransfer

    qs = WasteTransfer.objects.select_related("source_bin", "destination_main_bin", "collector", "zone", "collection_record__request")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user)
    if user.role == Role.WASTE_COLLECTOR:
        return qs.filter(collector=user)
    if user.role == Role.MAIN_BIN_MANAGER:
        return qs.filter(destination_main_bin_id__in=list(main_bin_ids_managed_by(user)))
    return qs.none()


def vehicles(user):
    from apps.vehicles.models import Vehicle

    qs = Vehicle.objects.select_related("home_zone")
    if user.is_monitor_role:
        return qs
    if user.role == Role.DRIVER:
        return qs.filter(assignments__driver=user, assignments__is_active=True)
    if user.role in (Role.ZONE_MANAGER, Role.MAIN_BIN_MANAGER):
        return qs.filter(Q(home_zone_id__in=zone_ids_for(user) or []) | Q(pickups__zone_id__in=zone_ids_for(user) or [])).distinct()
    return qs.none()


def complaints(user):
    from apps.complaints.models import Complaint

    qs = Complaint.objects.select_related("household", "zone", "submitted_by", "assigned_to", "bin")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return qs.filter(Q(zone_id__in=zone_ids_for(user)) | Q(submitted_by=user))
    if user.role == Role.HOUSEHOLD:
        return qs.filter(Q(submitted_by=user) | Q(household__members__user=user, household__members__is_active=True)).distinct()
    return qs.filter(Q(submitted_by=user) | Q(assigned_to=user))


def users(user):
    from apps.accounts.models import User

    qs = User.objects.all().select_related("profile")
    if user.is_super_admin:
        return qs
    if user.role == Role.ADMIN:
        return qs.exclude(role=Role.SUPER_ADMIN)
    if user.role == Role.PLATFORM_STAFF:
        return qs.exclude(role__in=[Role.SUPER_ADMIN, Role.ADMIN])
    if user.role == Role.ZONE_MANAGER:
        ids = zone_ids_for(user)
        return qs.filter(Q(pk=user.pk) | Q(zone_assignments__zone_id__in=ids, zone_assignments__is_active=True)).distinct()
    return qs.filter(pk=user.pk)


def bills(user):
    from apps.billing.models import MonthlyBill

    qs = MonthlyBill.objects.select_related("household", "zone")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user)
    if user.role == Role.HOUSEHOLD:
        return qs.filter(household__members__user=user, household__members__is_active=True)
    return qs.none()


def payments(user):
    from apps.billing.models import Payment

    qs = Payment.objects.select_related("bill", "household", "paid_by", "recorded_by")
    if user.is_monitor_role:
        return qs
    if user.role == Role.ZONE_MANAGER:
        return _by_zone(qs, user, "bill__zone_id")
    if user.role == Role.HOUSEHOLD:
        return qs.filter(household__members__user=user, household__members__is_active=True)
    return qs.none()
