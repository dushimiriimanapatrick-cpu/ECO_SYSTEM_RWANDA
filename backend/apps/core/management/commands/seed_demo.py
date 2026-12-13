"""Create a development dataset (fictional people; real public Rwandan place names).

    python manage.py seed_demo                      # structure only (no readings)
    python manage.py seed_demo --history-days 14    # + simulated history through the real pipeline

Simulated history is produced by sending simulated telemetry through
``ingest_telemetry`` and running the real collection services, so every number
on the dashboards is derived exactly as it would be from live devices.
Device API keys for the simulator are written to iot/simulation/devices.local.json
(git-ignored).
"""
import json
import random
from datetime import time, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.bins.models import Bin, MainCollectionPoint, WasteType
from apps.bins.services import provision_household_bins
from apps.collections.models import CollectionRequest, CollectionSchedule
from apps.core.models import ensure_default_settings
from apps.households.models import Household, HouseholdMember
from apps.iot.models import IoTDevice, Sensor
from apps.locations.models import Cell, District, Province, Sector, Village
from apps.vehicles.models import DisposalFacility, DriverProfile, Vehicle, VehicleAssignment
from apps.zones.models import Zone, ZoneAssignment

GEO = {
    "Kigali City": {
        "Gasabo": {"Kimironko": {"Bibare": ["Imena", "Ingenzi"], "Kibagabaga": ["Akintwari", "Urugwiro"]},
                   "Remera": {"Rukiri I": ["Amahoro", "Ubumwe"]}},
        "Kicukiro": {"Niboye": {"Niboye": ["Gatare", "Kinunga"]}},
    },
}
ZONES = [
    ("Kimironko Zone A", "Gasabo", ["Kimironko"], (-1.9441, 30.1270)),
    ("Remera Zone B", "Gasabo", ["Remera"], (-1.9580, 30.1065)),
]
ZONE_FEES = {"Kimironko Zone A": Decimal("3000"), "Remera Zone B": Decimal("2500")}  # RWF per household per month
FIRST = ["Aline", "Eric", "Diane", "Jean", "Claudine", "Patrick", "Grace", "Olivier", "Sandrine", "Emmanuel", "Josiane", "David"]
LAST = ["Uwase", "Habimana", "Mukamana", "Niyonzima", "Ingabire", "Mugisha", "Uwimana", "Nshimiyimana", "Iradukunda", "Bizimana"]


class Command(BaseCommand):
    help = "Seed a demo dataset for development and testing (never use in production)."

    def add_arguments(self, parser):
        parser.add_argument("--password", default="EcoSmart#2026", help="Password for all demo accounts")
        parser.add_argument("--households-per-zone", type=int, default=6)
        parser.add_argument("--history-days", type=int, default=0, help="Simulate N days of readings & collections")
        parser.add_argument("--force", action="store_true", help="Seed even if data already exists")

    def handle(self, *args, **o):
        if not settings.DEBUG and not o["force"]:
            raise CommandError("Refusing to seed demo data with DEBUG=False (use --force if you really mean it).")
        if Zone.objects.exists() and not o["force"]:
            raise CommandError("Data already exists. Use --force to add demo data anyway.")
        random.seed(2026)
        self.password = o["password"]
        with transaction.atomic():
            ensure_default_settings()
            villages = self._geo()
            staff = self._staff()
            zones = self._zones(villages, staff, o["households_per_zone"])
            self._fleet(zones)
        keys = self._device_keys()
        self.stdout.write(self.style.SUCCESS(f"Seeded {Zone.objects.count()} zones, {Household.objects.count()} households, "
                                             f"{Bin.objects.count()} bins, {IoTDevice.objects.count()} devices."))
        if o["history_days"]:
            self._simulate_history(o["history_days"])
        from django.core.management import call_command

        call_command("seed_billing", force=o["force"], stdout=self.stdout)
        self.stdout.write(f"Device keys for the simulator: {keys}")
        self.stdout.write("Demo logins (password: %s): superadmin, admin, staff, zonemanager, collector1, collector2, "
                          "binmanager, driver1, driver2, household1 ... household%d" % (self.password, Household.objects.count()))

    # ------------------------------------------------------------------
    def _user(self, username, role, first, last, **extra):
        user, created = User.objects.get_or_create(username=username, defaults={"role": role, "first_name": first, "last_name": last,
                                                                                 "email": f"{username}@example.org", **extra})
        if created:
            user.set_password(self.password)
            user.save()
        return user

    def _geo(self):
        villages = {}
        for prov, districts in GEO.items():
            p, _ = Province.objects.get_or_create(name=prov)
            for dist, sectors in districts.items():
                d, _ = District.objects.get_or_create(province=p, name=dist)
                for sec, cells in sectors.items():
                    s, _ = Sector.objects.get_or_create(district=d, name=sec)
                    for cell, vills in cells.items():
                        c, _ = Cell.objects.get_or_create(sector=s, name=cell)
                        for v in vills:
                            villages.setdefault(sec, []).append(Village.objects.get_or_create(cell=c, name=v)[0])
        return villages

    def _staff(self):
        return {
            "superadmin": self._user("superadmin", Role.SUPER_ADMIN, "Super", "Admin", is_staff=True, is_superuser=True),
            "admin": self._user("admin", Role.ADMIN, "Alice", "Admin"),
            "staff": self._user("staff", Role.PLATFORM_STAFF, "Paul", "Staff"),
            "zonemanager": self._user("zonemanager", Role.ZONE_MANAGER, "Zoe", "Manager", phone_number="+250788100001"),
            "zonemanager2": self._user("zonemanager2", Role.ZONE_MANAGER, "Zack", "Manager", phone_number="+250788100002"),
            "collector1": self._user("collector1", Role.WASTE_COLLECTOR, "Claude", "Collector", phone_number="+250788200001"),
            "collector2": self._user("collector2", Role.WASTE_COLLECTOR, "Chantal", "Collector", phone_number="+250788200002"),
            "collector3": self._user("collector3", Role.WASTE_COLLECTOR, "Cedric", "Collector", phone_number="+250788200003"),
            "binmanager": self._user("binmanager", Role.MAIN_BIN_MANAGER, "Bella", "Binmanager", phone_number="+250788300001"),
            "binmanager2": self._user("binmanager2", Role.MAIN_BIN_MANAGER, "Boris", "Binmanager", phone_number="+250788300002"),
            "driver1": self._user("driver1", Role.DRIVER, "Daniel", "Driver", phone_number="+250788400001"),
            "driver2": self._user("driver2", Role.DRIVER, "Delphine", "Driver", phone_number="+250788400002"),
        }

    def _zones(self, villages, staff, per_zone):
        admin = staff["admin"]
        zone_staff = [
            (staff["zonemanager"], [staff["collector1"], staff["collector2"]], staff["binmanager"]),
            (staff["zonemanager2"], [staff["collector3"]], staff["binmanager2"]),
        ]
        hh_counter = Household.objects.count()
        dev_counter = IoTDevice.objects.count()
        zones = []
        for (name, district, sectors, (lat, lng)), (mgr, collectors, binmgr) in zip(ZONES, zone_staff):
            d = District.objects.get(name=district)
            zone, _ = Zone.objects.get_or_create(name=name, defaults={
                "district": d, "center_latitude": Decimal(str(lat)), "center_longitude": Decimal(str(lng)),
                "description": f"Waste collection zone covering {', '.join(sectors)}", "monthly_fee": ZONE_FEES.get(name),
                "boundary_geojson": {"type": "Polygon", "coordinates": [[
                    [lng - 0.008, lat - 0.006], [lng + 0.008, lat - 0.006], [lng + 0.008, lat + 0.006], [lng - 0.008, lat + 0.006], [lng - 0.008, lat - 0.006]]]},
            })
            zone.sectors.set(Sector.objects.filter(name__in=sectors))
            zones.append(zone)
            for user, role in [(mgr, "ZONE_MANAGER"), (binmgr, "MAIN_BIN_MANAGER")] + [(c, "WASTE_COLLECTOR") for c in collectors]:
                ZoneAssignment.objects.get_or_create(zone=zone, user=user, assignment_role=role, is_active=True, defaults={"assigned_by": admin})
            zone_villages = [v for s in sectors for v in villages.get(s, [])]
            for i in range(per_zone):
                hh_counter += 1
                first, last = random.choice(FIRST), random.choice(LAST)
                hh_user = self._user(f"household{hh_counter}", Role.HOUSEHOLD, first, last, phone_number=f"+25078850{hh_counter:04d}")
                hh = Household.objects.create(
                    name=f"{last} household", representative_name=f"{first} {last}", contact_number=hh_user.phone_number,
                    email=hh_user.email, zone=zone, village=random.choice(zone_villages) if zone_villages else None,
                    address_line=f"KG {random.randint(1, 600)} St, house {random.randint(1, 90)}",
                    latitude=Decimal(str(round(lat + random.uniform(-0.005, 0.005), 6))),
                    longitude=Decimal(str(round(lng + random.uniform(-0.006, 0.006), 6))), registered_by=admin,
                )
                HouseholdMember.objects.create(household=hh, user=hh_user, is_primary=True, relationship="Head of household")
                for b in provision_household_bins(hh, actor=admin):
                    dev_counter += 1
                    self._device(b, dev_counter)
            point = MainCollectionPoint.objects.create(
                name=f"{sectors[0]} main collection point", zone=zone, manager=binmgr, address_line=f"{sectors[0]} market road",
                latitude=Decimal(str(round(lat - 0.002, 6))), longitude=Decimal(str(round(lng + 0.002, 6))),
            )
            for wt in (WasteType.PERISHABLE, WasteType.NON_PERISHABLE):
                b = Bin.objects.create(category=Bin.Category.MAIN, waste_type=wt, zone=zone, collection_point=point,
                                       label=f"{point.name} – {WasteType(wt).label}", max_weight_kg=Decimal("150"),
                                       height_cm=Decimal("150"), latitude=point.latitude, longitude=point.longitude,
                                       installed_at=timezone.localdate())
                dev_counter += 1
                self._device(b, dev_counter)
            for wt, day in ((WasteType.PERISHABLE, 1), (WasteType.PERISHABLE, 4), (WasteType.NON_PERISHABLE, 5)):
                CollectionSchedule.objects.get_or_create(zone=zone, waste_type=wt, weekday=day, defaults={"start_time": time(7), "end_time": time(11)})
        return zones

    def _device(self, bin_obj, n):
        main = bin_obj.category == Bin.Category.MAIN
        device = IoTDevice.objects.create(
            device_id=f"ESP32-{n:03d}", name=f"{'Main' if main else 'Household'} node {bin_obj.code}", bin=bin_obj,
            device_type=IoTDevice.DeviceType.MAIN_BIN_NODE if main else IoTDevice.DeviceType.HOUSEHOLD_BIN_NODE,
            mode=IoTDevice.Mode.SIMULATED, mqtt_username=f"ESP32-{n:03d}",
        )
        types = [Sensor.SensorType.ULTRASONIC, Sensor.SensorType.SIMULATED_WEIGHT]
        if bin_obj.waste_type == WasteType.PERISHABLE:
            types.append(Sensor.SensorType.TEMPERATURE)
        for t in types:
            Sensor.objects.create(device=device, sensor_type=t)
        return device

    def _fleet(self, zones):
        for i, (reg, cap, drv) in enumerate([("RAD 501 A", "4000", "driver1"), ("RAE 732 C", "2500", "driver2")]):
            v, _ = Vehicle.objects.get_or_create(registration_number=reg, defaults={"capacity_kg": Decimal(cap), "home_zone": zones[i % len(zones)]})
            driver = User.objects.get(username=drv)
            DriverProfile.objects.get_or_create(user=driver, defaults={"license_number": f"RW-DL-{1000 + i}"})
            if not VehicleAssignment.objects.filter(is_active=True, vehicle=v).exists():
                VehicleAssignment.objects.create(vehicle=v, driver=driver, starts_at=timezone.now())
        facilities = [  # coordinates let drivers see the delivery destination on the Route map
            ("Nduba landfill", "LANDFILL", True, True, "-1.869000", "30.105000"),
            ("Kigali composting plant", "COMPOSTING", True, False, "-1.875500", "30.112000"),
            ("Kigali recycling centre", "RECYCLING", False, True, "-1.930000", "30.155000"),
        ]
        for name, kind, perishable, non_perishable, lat, lng in facilities:
            fac, _ = DisposalFacility.objects.get_or_create(name=name, defaults={
                "facility_type": kind, "accepts_perishable": perishable, "accepts_non_perishable": non_perishable})
            if fac.latitude is None:
                DisposalFacility.objects.filter(pk=fac.pk).update(latitude=Decimal(lat), longitude=Decimal(lng))

    def _device_keys(self):
        out = Path(settings.BASE_DIR).parent / "iot" / "simulation" / "devices.local.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        devices = []
        for d in IoTDevice.objects.select_related("bin__zone"):
            devices.append({"device_id": d.device_id, "api_key": d.rotate_api_key(), "bin_id": d.bin.code, "zone_id": d.bin.zone.code,
                            "waste_type": d.bin.waste_type, "category": d.bin.category, "height_cm": float(d.bin.height_cm),
                            "max_weight_kg": float(d.bin.max_weight_kg)})
        out.write_text(json.dumps({"generated_at": timezone.now().isoformat(), "devices": devices}, indent=2), encoding="utf-8")
        return out

    # ------------------------------------------------------------------ simulated history
    def _simulate_history(self, days):
        from apps.collections import services as cs
        from apps.iot.services import ingest_telemetry
        from apps.transfers.services import record_transfer

        self.stdout.write(f"Simulating {days} days of telemetry and collections through the real pipeline…")
        start = timezone.now() - timedelta(days=days)
        devices = list(IoTDevice.objects.select_related("bin__zone").filter(bin__category="HOUSEHOLD"))
        state = {d.pk: random.uniform(0, 30) for d in devices}
        facility = {"PERISHABLE": DisposalFacility.objects.get(name="Kigali composting plant"),
                    "NON_PERISHABLE": DisposalFacility.objects.get(name="Kigali recycling centre")}
        msg = 0
        for step in range(days * 4):  # every 6 hours
            ts = start + timedelta(hours=6 * step)
            for d in devices:
                state[d.pk] = min(100.0, state[d.pk] + random.uniform(3, 12))
                fill = state[d.pk]
                b = d.bin
                msg += 1
                ingest_telemetry({
                    "device_id": d.device_id, "bin_id": b.code, "zone_id": b.zone.code, "waste_type": b.waste_type,
                    "distance_cm": round(float(b.height_cm) * (1 - fill / 100), 1),
                    "weight_kg": round(float(b.max_weight_kg) * fill / 100 * random.uniform(0.35, 0.55), 2),
                    "temperature_c": round(random.uniform(22, 31), 1) if b.waste_type == "PERISHABLE" else None,
                    "battery_percentage": max(20, 100 - step // 3), "timestamp": ts.isoformat(), "message_id": f"hist-{msg}",
                })
                req = CollectionRequest.objects.filter(bin=b, status__in=CollectionRequest.OPEN_STATUSES).first()
                if req and req.assigned_collector_id and random.random() < 0.8:
                    CollectionRequest.objects.filter(pk=req.pk).update(created_at=ts)
                    collected_at = ts + timedelta(hours=random.uniform(1, 5))
                    collector = req.assigned_collector
                    cs.accept_request(req, collector)
                    record = cs.confirm_collection(req, collector, collected_at=collected_at)
                    main = Bin.objects.filter(category="MAIN", zone=b.zone, waste_type=b.waste_type).first()
                    try:
                        record_transfer(req, main, collector, transferred_at=collected_at + timedelta(minutes=30))
                    except Exception:  # main bin cannot take more: run a truck cycle first
                        self._truck_cycle(main, facility, collected_at)
                        record_transfer(req, main, collector, transferred_at=collected_at + timedelta(minutes=45))
                    msg += 1
                    self._main_reading(main, collected_at + timedelta(minutes=50), f"hist-{msg}")
                    if main.truck_requests.filter(status__in=["PENDING", "TRUCK_REQUESTED"]).exists():
                        self._truck_cycle(main, facility, collected_at + timedelta(hours=2))
                        msg += 1
                        self._main_reading(main, collected_at + timedelta(hours=3), f"hist-{msg}")
                    state[d.pk] = random.uniform(0, 4)
                    msg += 1
                    ingest_telemetry({"device_id": d.device_id, "distance_cm": round(float(b.height_cm) * 0.98, 1), "weight_kg": 0.3,
                                      "timestamp": (collected_at + timedelta(minutes=5)).isoformat(), "message_id": f"hist-{msg}"})
                    _ = record
        self.stdout.write(self.style.SUCCESS("Simulated history created."))

    def _main_reading(self, main, when, message_id):
        """Simulated main-bin sensor: in simulation the 'physical' content equals the transfer ledger."""
        from apps.iot.services import ingest_telemetry

        main.refresh_from_db()
        ratio = min(1.0, float(main.ledger_weight_kg) / float(main.max_weight_kg))
        ingest_telemetry({"device_id": main.device.device_id, "weight_kg": float(main.ledger_weight_kg),
                          "distance_cm": round(float(main.height_cm) * (1 - ratio * 0.97), 1),
                          "timestamp": when.isoformat(), "message_id": message_id})

    def _truck_cycle(self, main, facility, when):
        from apps.collections import services as cs

        admin = User.objects.get(username="admin")
        manager = main.collection_point.manager or admin
        mbr = cs.manual_main_bin_request(main, manager)
        if mbr.status == "PENDING":
            mbr = cs.request_truck(mbr, manager)
        vehicle = Vehicle.objects.filter(status="AVAILABLE").first() or Vehicle.objects.first()
        driver = vehicle.current_driver
        cs.assign_truck(mbr, vehicle, driver, admin)
        cs.driver_accept(mbr, driver)
        cs.driver_depart(mbr, driver)
        main.refresh_from_db()
        cs.confirm_pickup(mbr, driver, pickup_weight_kg=main.ledger_weight_kg, picked_up_at=when)
        cs.confirm_delivery(mbr, driver, facility[main.waste_type], delivered_at=when + timedelta(hours=1))
