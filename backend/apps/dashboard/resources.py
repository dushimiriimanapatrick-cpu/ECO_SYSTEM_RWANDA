"""Declarative configuration of the web management pages.

Each resource page renders a searchable, filterable, paginated table backed by the
REST API (so the web dashboard uses exactly the same validation and RBAC as the
mobile app). Buttons are only shown to roles that the API would allow.
"""
from apps.accounts.models import Role

R = Role
ADMINS = [R.SUPER_ADMIN, R.ADMIN]
MONITORS = ADMINS + [R.PLATFORM_STAFF]
SUPERVISORS = MONITORS + [R.ZONE_MANAGER]
DISPATCH = MONITORS


def fk(api, label="name", value="id"):
    return {"api": api, "label": label, "value": value}


def choices(enum):
    return [{"value": v, "label": lbl} for v, lbl in enum.choices]


def _enums():
    from apps.billing.models import MonthlyBill, Payment
    from apps.bins.models import BinStatus, WasteType
    from apps.collections.models import CollectionRequest, MainBinCollectionRequest, Priority
    from apps.complaints.models import Complaint
    from apps.households.models import Household
    from apps.iot.models import IoTDevice
    from apps.notifications.models import Notification
    from apps.vehicles.models import DisposalFacility, Vehicle
    from apps.zones.models import Zone, ZoneAssignment

    return locals()


def build_resources():
    e = _enums()
    WASTE = choices(e["WasteType"])
    BOOL = [{"value": "true", "label": "Yes"}, {"value": "false", "label": "No"}]
    ZONE_FILTER = {"name": "zone", "label": "Zone", "source": fk("/api/zones/?page_size=200")}
    WASTE_FILTER = {"name": "waste_type", "label": "Category", "options": WASTE}

    return {
        # ------------------------------------------------------------ people
        "users": {
            "title": "User management", "icon": "people", "api": "/api/users/", "view_roles": SUPERVISORS,
            "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [
                {"field": "username", "label": "Username"}, {"field": "full_name", "label": "Name"},
                {"field": "role", "label": "Role", "type": "badge"}, {"field": "zone_names", "label": "Zone (location)"},
                {"field": "phone_number", "label": "Phone"},
                {"field": "email", "label": "E-mail"}, {"field": "is_active", "label": "Active", "type": "bool"},
                {"field": "last_login", "label": "Last login", "type": "datetime"},
            ],
            "filters": [{"name": "role", "label": "Role", "options": choices(R)}, {"name": "is_active", "label": "Active", "options": BOOL}],
            "form": [
                {"name": "username", "label": "Username", "required": True},
                {"name": "first_name", "label": "First name"}, {"name": "last_name", "label": "Last name"},
                {"name": "email", "label": "E-mail", "type": "email"}, {"name": "phone_number", "label": "Phone"},
                {"name": "role", "label": "Role", "type": "select", "options": choices(R), "required": True},
                {"name": "zone", "label": "Working zone (location)", "type": "fk", "source": fk("/api/zones/?page_size=200"), "create_only": True,
                 "help": "Required for waste collectors and households (a household account gets its household and bin(s) at once). "
                         "Also used for zone managers and main bin managers. Add more zones later in Zone assignment."},
                {"name": "bin_perishable", "label": "Household only: give a PERISHABLE bin", "type": "bool", "default": True, "create_only": True},
                {"name": "bin_non_perishable", "label": "Household only: give a NON-PERISHABLE bin", "type": "bool", "default": True,
                 "create_only": True, "help": "A household account must get at least one bin. Ignored for other roles."},
                {"name": "password", "label": "Initial password", "type": "password", "create_only": True, "required": True,
                 "help": "User must change it at first login."},
            ],
            "actions": [
                {"label": "Suspend", "icon": "slash-circle", "path": "suspend", "kind": "danger", "roles": ADMINS,
                 "show_if": {"is_active": True}, "fields": [{"name": "reason", "label": "Reason", "required": True}]},
                {"label": "Activate", "icon": "check-circle", "path": "activate", "roles": ADMINS, "show_if": {"is_active": False}, "confirm": "Re-activate this account?"},
            ],
        },
        "households": {
            "title": "Household management", "icon": "house-door", "api": "/api/households/", "view_roles": SUPERVISORS + [R.WASTE_COLLECTOR],
            "create_roles": ADMINS + [R.ZONE_MANAGER], "edit_roles": ADMINS + [R.ZONE_MANAGER],
            "help": "Households cannot sign up by themselves: the household, its sign-in account and its bin(s) are created "
                    "here when the bin is handed over (zone managers: in their own zones). Only name, zone, bin(s) and account "
                    "are needed now; fill in contact, village, address and GPS later with Edit. For an older household without "
                    "an account or a bin, use the row menu: Create sign-in account / Give a bin.",
            "columns": [
                {"field": "code", "label": "Household ID"}, {"field": "name", "label": "Household"},
                {"field": "representative_name", "label": "Representative"}, {"field": "contact_number", "label": "Contact"},
                {"field": "zone_name", "label": "Zone"}, {"field": "location_path", "label": "Location"},
                {"field": "account_username_display", "label": "Sign-in account"}, {"field": "bin_types", "label": "Bins", "type": "list"},
                {"field": "status", "label": "Status", "type": "badge"}, {"field": "registration_date", "label": "Registered", "type": "date"},
            ],
            "filters": [ZONE_FILTER, {"name": "status", "label": "Status", "options": choices(e["Household"].Status)}],
            "form": [
                {"name": "name", "label": "Household name", "required": True},
                {"name": "representative_name", "label": "Representative"},
                {"name": "contact_number", "label": "Contact number", "help": "Can be added later."}, {"name": "email", "label": "E-mail", "type": "email"},
                {"name": "zone", "label": "Zone", "type": "fk", "source": fk("/api/zones/?page_size=200"), "required": True},
                {"name": "village", "label": "Village", "type": "fk", "source": fk("/api/locations/villages/")},
                {"name": "address_line", "label": "Address / landmark"},
                {"name": "latitude", "label": "GPS latitude", "type": "decimal", "step": "0.000001"},
                {"name": "longitude", "label": "GPS longitude", "type": "decimal", "step": "0.000001"},
                {"name": "bin_perishable", "label": "Give a PERISHABLE bin (food, organic waste)", "type": "bool", "default": True, "create_only": True},
                {"name": "bin_non_perishable", "label": "Give a NON-PERISHABLE bin (plastic, paper, glass, metal)", "type": "bool", "default": True,
                 "create_only": True, "help": "At least one bin is required."},
                {"name": "account_username", "label": "Sign-in username for the household (mobile app)", "create_only": True,
                 "required": True, "help": "The household signs in to the app with this username."},
                {"name": "account_password", "label": "First password", "type": "password", "create_only": True, "required": True,
                 "help": "Give it to the household; they must change it at first sign-in."},
            ],
            "actions": [
                {"label": "Bins", "icon": "trash3", "url": "/manage/bins/?household={id}"},
                {"label": "Give a bin", "icon": "plus-square", "path": "provision-bins", "roles": ADMINS + [R.ZONE_MANAGER],
                 "help": "Hand over a bin to this household. A bin of a type it already has is not duplicated.",
                 "fields": [{"name": "waste_type", "label": "Bin", "type": "select", "required": True, "options": [
                     {"value": "PERISHABLE", "label": "Perishable (food, organic)"},
                     {"value": "NON_PERISHABLE", "label": "Non-perishable (plastic, paper, glass, metal)"}]}]},
                {"label": "Create sign-in account", "icon": "person-plus", "path": "create-account", "roles": ADMINS + [R.ZONE_MANAGER],
                 "show_if": {"has_account": False},
                 "help": "For a household created earlier without an account. The household must change the password at first sign-in.",
                 "fields": [{"name": "username", "label": "Username", "required": True},
                            {"name": "password", "label": "First password", "type": "password", "required": True}]},
                {"label": "Assign collector", "icon": "person-check", "path": "assign-collector", "roles": ADMINS,
                 "help": "Only collectors working in this household's zone are listed. The collector gets the household's "
                         "collection requests automatically when a bin is full.",
                 "fields": [{"name": "collector", "label": "Waste collector of the zone", "type": "fk", "source": fk("/api/users/?role=WASTE_COLLECTOR&is_active=true&zone={zone}&page_size=200", "full_name")}]},
                {"label": "Deactivate", "icon": "pause-circle", "path": "deactivate", "kind": "danger", "roles": ADMINS,
                 "show_if": {"status": "ACTIVE"}, "confirm": "Deactivate this household?"},
                {"label": "Activate", "icon": "play-circle", "path": "activate", "roles": ADMINS, "show_if": {"status": ["INACTIVE", "SUSPENDED"]}},
            ],
        },
        "household-members": {
            "title": "Household accounts", "icon": "person-badge", "api": "/api/household-members/", "view_roles": ADMINS,
            "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [{"field": "household", "label": "Household #"}, {"field": "username", "label": "Username"},
                        {"field": "user_name", "label": "Name"}, {"field": "is_primary", "label": "Primary", "type": "bool"},
                        {"field": "relationship", "label": "Relationship"}, {"field": "is_active", "label": "Active", "type": "bool"}],
            "filters": [{"name": "household", "label": "Household", "source": fk("/api/households/?page_size=200")}],
            "form": [
                {"name": "household", "label": "Household", "type": "fk", "source": fk("/api/households/?page_size=200"), "required": True},
                {"name": "user", "label": "User account", "type": "fk", "source": fk("/api/users/?role=HOUSEHOLD&page_size=200", "full_name"), "required": True},
                {"name": "is_primary", "label": "Primary account", "type": "bool"}, {"name": "relationship", "label": "Relationship"},
                {"name": "is_active", "label": "Active", "type": "bool", "default": True},
            ],
        },
        "household-registrations": {
            "title": "Household registrations", "icon": "person-plus", "api": "/api/household-registrations/",
            "view_roles": SUPERVISORS,
            "help": "Older sign-ups from the mobile app (self sign-up is now turned off: new households are created in "
                    "Household management). Approve creates the household, links the account and creates the chosen bins.",
            "columns": [
                {"field": "code", "label": "Registration"}, {"field": "submitted_at", "label": "Sent", "type": "datetime"},
                {"field": "household_name", "label": "Household"}, {"field": "representative_name", "label": "Representative"},
                {"field": "contact_number", "label": "Phone"}, {"field": "username", "label": "Account"},
                {"field": "zone_name", "label": "Zone"}, {"field": "address_line", "label": "Address"},
                {"field": "has_location", "label": "GPS", "type": "bool"}, {"field": "status", "label": "Status", "type": "badge"},
                {"field": "household_code", "label": "Household #"}, {"field": "rejection_reason", "label": "Reason"},
            ],
            "filters": [{"name": "status", "label": "Status", "options": [["PENDING", "Waiting for approval"], ["APPROVED", "Approved"], ["REJECTED", "Rejected"]]},
                        ZONE_FILTER],
            "actions": [
                {"label": "Approve", "icon": "check2-circle", "path": "approve", "method": "PATCH", "roles": ADMINS, "show_if": {"status": "PENDING"},
                 "help": "Check the details, choose the zone (and village / GPS if known). The household, its account link and both bins are created.",
                 "fields": [
                     {"name": "household_name", "label": "Household name", "required": True},
                     {"name": "representative_name", "label": "Representative"},
                     {"name": "contact_number", "label": "Phone", "required": True},
                     {"name": "zone", "label": "Zone", "type": "fk", "source": fk("/api/zones/?page_size=200"), "required": True},
                     {"name": "village", "label": "Village", "type": "fk", "source": fk("/api/locations/villages/?page_size=200")},
                     {"name": "address_line", "label": "House / street / landmark"},
                     {"name": "latitude", "label": "GPS latitude", "type": "decimal", "step": "0.000001"},
                     {"name": "longitude", "label": "GPS longitude", "type": "decimal", "step": "0.000001"},
                     {"name": "bin_perishable", "label": "Give a PERISHABLE bin", "type": "bool", "default": True},
                     {"name": "bin_non_perishable", "label": "Give a NON-PERISHABLE bin", "type": "bool", "default": True,
                      "help": "At least one bin is required."},
                     {"name": "collector", "label": "Responsible waste collector (optional)", "type": "fk", "source": fk("/api/users/?role=WASTE_COLLECTOR&is_active=true&zone={zone}&page_size=200", "full_name"),
                      "help": "Must work in the zone chosen above. Empty: the zone's collectors get this household's full bins automatically."},
                 ]},
                {"label": "Reject", "icon": "x-circle", "path": "reject", "roles": ADMINS, "kind": "danger", "show_if": {"status": "PENDING"},
                 "help": "The household is told the reason and can correct the details in the app.",
                 "fields": [{"name": "reason", "label": "Reason", "required": True}]},
            ],
        },
        # ------------------------------------------------------------ zones & geography
        "zones": {
            "title": "Zone management", "icon": "geo-alt", "api": "/api/zones/", "view_roles": SUPERVISORS,
            "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [
                {"field": "code", "label": "Zone ID"}, {"field": "name", "label": "Zone"}, {"field": "district_name", "label": "District"},
                {"field": "household_count", "label": "Households"}, {"field": "bin_count", "label": "Bins"},
                {"field": "effective_monthly_fee", "label": "Monthly fee (RWF)", "type": "money"},
                {"field": "managers", "label": "Zone managers", "type": "list", "item": "name"},
                {"field": "status", "label": "Status", "type": "badge"},
            ],
            "filters": [{"name": "status", "label": "Status", "options": choices(e["Zone"].Status)}],
            "form": [
                {"name": "name", "label": "Zone name", "required": True}, {"name": "description", "label": "Description", "type": "textarea"},
                {"name": "district", "label": "District", "type": "fk", "source": fk("/api/locations/districts/")},
                {"name": "center_latitude", "label": "Centre latitude", "type": "decimal", "step": "0.000001"},
                {"name": "center_longitude", "label": "Centre longitude", "type": "decimal", "step": "0.000001"},
                {"name": "status", "label": "Status", "type": "select", "options": choices(e["Zone"].Status), "default": "ACTIVE"},
                {"name": "monthly_fee", "label": "Monthly fee per household (RWF)", "type": "decimal", "step": "1",
                 "help": "Leave empty to use the platform default (System settings → billing.default_monthly_fee)."},
                {"name": "boundary_geojson", "label": "Boundary (GeoJSON Polygon)", "type": "json"},
            ],
            "actions": [
                {"label": "Staff", "icon": "person-gear", "url": "/manage/zone-assignments/?zone={id}"},
                {"label": "Households", "icon": "house", "url": "/manage/households/?zone={id}"},
                {"label": "Bills", "icon": "receipt", "url": "/manage/bills/?zone={id}"},
            ],
        },
        "zone-assignments": {
            "title": "Zone assignment", "icon": "diagram-3", "api": "/api/zone-assignments/", "view_roles": ADMINS, "create_roles": ADMINS,
            "columns": [{"field": "zone_name", "label": "Zone"}, {"field": "user_name", "label": "Staff member"},
                        {"field": "assignment_role", "label": "Role", "type": "badge"}, {"field": "is_active", "label": "Active", "type": "bool"},
                        {"field": "created_at", "label": "Since", "type": "datetime"}, {"field": "ended_at", "label": "Ended", "type": "datetime"}],
            "filters": [ZONE_FILTER, {"name": "assignment_role", "label": "Role", "options": choices(e["ZoneAssignment"].AssignmentRole)},
                        {"name": "is_active", "label": "Active", "options": BOOL}],
            "form": [
                {"name": "zone", "label": "Zone", "type": "fk", "source": fk("/api/zones/?page_size=200"), "required": True},
                {"name": "assignment_role", "label": "Role", "type": "select", "options": choices(e["ZoneAssignment"].AssignmentRole), "required": True},
                {"name": "user", "label": "Staff member", "type": "fk", "source": fk("/api/users/?is_active=true&page_size=200", "full_name"), "required": True,
                 "help": "The user's account role must match the assignment role."},
            ],
            "actions": [{"label": "End", "icon": "x-circle", "path": "end", "kind": "danger", "roles": ADMINS, "show_if": {"is_active": True},
                         "confirm": "End this assignment?"}],
        },
        "provinces": {"title": "Provinces", "icon": "map", "api": "/api/locations/provinces/", "view_roles": MONITORS, "create_roles": ADMINS, "edit_roles": ADMINS,
                      "columns": [{"field": "name", "label": "Province"}, {"field": "code", "label": "Code"}, {"field": "is_active", "label": "Active", "type": "bool"}],
                      "form": [{"name": "name", "label": "Name", "required": True}, {"name": "code", "label": "Code"}]},
        "districts": {"title": "Districts", "icon": "map", "api": "/api/locations/districts/", "view_roles": MONITORS, "create_roles": ADMINS, "edit_roles": ADMINS,
                      "columns": [{"field": "name", "label": "District"}, {"field": "province", "label": "Province #"}, {"field": "code", "label": "Code"}],
                      "filters": [{"name": "province", "label": "Province", "source": fk("/api/locations/provinces/")}],
                      "form": [{"name": "province", "label": "Province", "type": "fk", "source": fk("/api/locations/provinces/"), "required": True},
                               {"name": "name", "label": "Name", "required": True}, {"name": "code", "label": "Code"}]},
        "sectors": {"title": "Sectors", "icon": "map", "api": "/api/locations/sectors/", "view_roles": MONITORS, "create_roles": ADMINS, "edit_roles": ADMINS,
                    "columns": [{"field": "name", "label": "Sector"}, {"field": "district", "label": "District #"}, {"field": "code", "label": "Code"}],
                    "filters": [{"name": "district", "label": "District", "source": fk("/api/locations/districts/")}],
                    "form": [{"name": "district", "label": "District", "type": "fk", "source": fk("/api/locations/districts/"), "required": True},
                             {"name": "name", "label": "Name", "required": True}, {"name": "code", "label": "Code"}]},
        "cells": {"title": "Cells", "icon": "map", "api": "/api/locations/cells/", "view_roles": MONITORS, "create_roles": ADMINS, "edit_roles": ADMINS,
                  "columns": [{"field": "name", "label": "Cell"}, {"field": "sector", "label": "Sector #"}, {"field": "code", "label": "Code"}],
                  "filters": [{"name": "sector", "label": "Sector", "source": fk("/api/locations/sectors/")}],
                  "form": [{"name": "sector", "label": "Sector", "type": "fk", "source": fk("/api/locations/sectors/"), "required": True},
                           {"name": "name", "label": "Name", "required": True}, {"name": "code", "label": "Code"}]},
        "villages": {"title": "Villages", "icon": "map", "api": "/api/locations/villages/", "view_roles": MONITORS, "create_roles": ADMINS, "edit_roles": ADMINS,
                     "columns": [{"field": "name", "label": "Village"}, {"field": "cell", "label": "Cell #"}, {"field": "code", "label": "Code"}],
                     "filters": [{"name": "cell", "label": "Cell", "source": fk("/api/locations/cells/")}],
                     "form": [{"name": "cell", "label": "Cell", "type": "fk", "source": fk("/api/locations/cells/"), "required": True},
                              {"name": "name", "label": "Name", "required": True}, {"name": "code", "label": "Code"}]},
        # ------------------------------------------------------------ bins
        "bins": {
            "title": "Household bins", "icon": "trash3", "api": "/api/bins/", "fixed_params": {"category": "HOUSEHOLD", "is_active": "true"},
            "view_roles": SUPERVISORS + [R.WASTE_COLLECTOR, R.HOUSEHOLD], "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [
                {"field": "code", "label": "Bin ID", "type": "link", "url": "/bins/{id}/"}, {"field": "waste_type", "label": "Category", "type": "badge"},
                {"field": "household_name", "label": "Household"}, {"field": "zone_name", "label": "Zone"},
                {"field": "fill_level_percent", "label": "Fill level", "type": "progress"},
                {"field": "current_weight_kg", "label": "Weight", "type": "kg"}, {"field": "status", "label": "Status", "type": "badge"},
                {"field": "device_id", "label": "Device"}, {"field": "assigned_collector_name", "label": "Collector"},
                {"field": "last_reading_at", "label": "Last reading", "type": "datetime"},
            ],
            "filters": [ZONE_FILTER, WASTE_FILTER, {"name": "status", "label": "Status", "options": choices(e["BinStatus"])},
                        {"name": "household", "label": "Household", "source": fk("/api/households/?page_size=200")},
                        {"name": "assigned_collector", "label": "Collector", "source": fk("/api/users/?role=WASTE_COLLECTOR&is_active=true&page_size=200", "full_name")}],
            "form": [
                {"name": "category", "type": "hidden", "default": "HOUSEHOLD"},
                {"name": "household", "label": "Household", "type": "fk", "source": fk("/api/households/?page_size=200"), "required": True},
                {"name": "waste_type", "label": "Category", "type": "select", "options": WASTE, "required": True},
                {"name": "label", "label": "Label"},
                {"name": "max_weight_kg", "label": "Max weight (kg)", "type": "decimal", "default": "40", "required": True},
                {"name": "height_cm", "label": "Bin height (cm)", "type": "decimal", "default": "60", "required": True,
                 "help": "Distance from the ultrasonic sensor to the bin floor."},
                {"name": "volume_liters", "label": "Volume (L)", "type": "decimal"},
                {"name": "assigned_collector", "label": "Responsible waste collector", "type": "fk", "source": fk("/api/users/?role=WASTE_COLLECTOR&is_active=true&zone={zone}&page_size=200", "full_name"), "edit_only": True,
                 "help": "Collectors of this bin's zone. Gets this bin's collection requests automatically when it is full; "
                         "empty: the zone's collectors take it. A collector can be responsible for many bins."},
            ],
            "actions": [
                {"label": "Details", "icon": "graph-up", "url": "/bins/{id}/"},
                {"label": "Replace", "icon": "arrow-repeat", "path": "replace", "roles": ADMINS, "kind": "warning",
                 "fields": [{"name": "reason", "label": "Reason", "required": True}]},
                {"label": "Maintenance on", "icon": "tools", "path": "maintenance", "roles": ADMINS, "body": {"enable": True},
                 "show_if": {"status": ["EMPTY", "NORMAL", "FILLING", "ALMOST_FULL", "FULL", "OFFLINE", "COLLECTED"]}},
                {"label": "Maintenance off", "icon": "check2", "path": "maintenance", "roles": ADMINS, "body": {"enable": False}, "show_if": {"status": "MAINTENANCE"}},
            ],
        },
        "main-bins": {
            "title": "Main collection bins", "icon": "box-seam", "api": "/api/bins/", "fixed_params": {"category": "MAIN", "is_active": "true"},
            "view_roles": SUPERVISORS + [R.MAIN_BIN_MANAGER, R.WASTE_COLLECTOR], "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [
                {"field": "code", "label": "Bin ID", "type": "link", "url": "/bins/{id}/"}, {"field": "waste_type", "label": "Category", "type": "badge"},
                {"field": "collection_point_name", "label": "Collection point"}, {"field": "zone_name", "label": "Zone"},
                {"field": "fill_level_percent", "label": "Fill level", "type": "progress"},
                {"field": "weight_utilization_percent", "label": "Weight util.", "type": "progress"},
                {"field": "current_weight_kg", "label": "Measured", "type": "kg"}, {"field": "ledger_weight_kg", "label": "Ledger", "type": "kg"},
                {"field": "status", "label": "Status", "type": "badge"}, {"field": "open_request.code", "label": "Truck request"},
            ],
            "filters": [ZONE_FILTER, WASTE_FILTER, {"name": "status", "label": "Status", "options": choices(e["BinStatus"])}],
            "form": [
                {"name": "category", "type": "hidden", "default": "MAIN"},
                {"name": "collection_point", "label": "Collection point", "type": "fk", "source": fk("/api/collection-points/?page_size=200"), "required": True},
                {"name": "waste_type", "label": "Category", "type": "select", "options": WASTE, "required": True},
                {"name": "label", "label": "Label"},
                {"name": "max_weight_kg", "label": "Max weight (kg)", "type": "decimal", "default": "300", "required": True},
                {"name": "height_cm", "label": "Bin height (cm)", "type": "decimal", "default": "150", "required": True},
                {"name": "volume_liters", "label": "Volume (L)", "type": "decimal"},
            ],
            "actions": [
                {"label": "Details", "icon": "graph-up", "url": "/bins/{id}/"},
                {"label": "Request truck", "icon": "truck", "api": "/api/main-bins/{id}/request-truck/", "roles": [R.MAIN_BIN_MANAGER] + MONITORS,
                 "confirm": "Request a truck for this main bin?", "fields": [{"name": "notes", "label": "Notes", "type": "textarea"}]},
            ],
        },
        "collection-points": {
            "title": "Main collection points", "icon": "pin-map", "api": "/api/collection-points/", "view_roles": SUPERVISORS + [R.MAIN_BIN_MANAGER],
            "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [{"field": "code", "label": "ID"}, {"field": "name", "label": "Name"}, {"field": "zone_name", "label": "Zone"},
                        {"field": "manager_name", "label": "Main bin manager"}, {"field": "address_line", "label": "Address"},
                        {"field": "bins", "label": "Bins", "type": "list", "item": "code"}, {"field": "is_active", "label": "Active", "type": "bool"}],
            "filters": [ZONE_FILTER],
            "form": [
                {"name": "name", "label": "Name", "required": True},
                {"name": "zone", "label": "Zone", "type": "fk", "source": fk("/api/zones/?page_size=200"), "required": True},
                {"name": "manager", "label": "Main bin manager", "type": "fk", "source": fk("/api/users/?role=MAIN_BIN_MANAGER&page_size=200", "full_name")},
                {"name": "address_line", "label": "Address"},
                {"name": "latitude", "label": "Latitude", "type": "decimal", "step": "0.000001"},
                {"name": "longitude", "label": "Longitude", "type": "decimal", "step": "0.000001"},
            ],
        },
        # ------------------------------------------------------------ IoT
        "devices": {
            "title": "IoT device management", "icon": "cpu", "api": "/api/iot/devices/", "view_roles": SUPERVISORS + [R.MAIN_BIN_MANAGER],
            "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [
                {"field": "device_id", "label": "Device ID"}, {"field": "name", "label": "Name"}, {"field": "mode", "label": "Mode", "type": "badge"},
                {"field": "bin_code", "label": "Bin", "type": "link", "url": "/bins/{bin}/"}, {"field": "zone_name", "label": "Zone"},
                {"field": "connection_status", "label": "Status", "type": "badge"}, {"field": "battery_percentage", "label": "Battery %"},
                {"field": "power_source", "label": "Power", "type": "badge"}, {"field": "solar_voltage", "label": "Solar V"},
                {"field": "power_mode", "label": "Power mode", "type": "badge"},
                {"field": "firmware_version", "label": "Firmware"}, {"field": "last_seen_at", "label": "Last seen", "type": "datetime"},
            ],
            "filters": [{"name": "connection_status", "label": "Status", "options": choices(e["IoTDevice"].ConnectionStatus)},
                        {"name": "mode", "label": "Mode", "options": choices(e["IoTDevice"].Mode)},
                        {"name": "bin__zone", "label": "Zone", "source": fk("/api/zones/?page_size=200")}],
            "form": [
                {"name": "device_id", "label": "Device ID (firmware)", "required": True, "help": "e.g. ESP32-001"},
                {"name": "name", "label": "Name", "required": True},
                {"name": "device_type", "label": "Type", "type": "select", "options": choices(e["IoTDevice"].DeviceType), "required": True},
                {"name": "mode", "label": "Mode", "type": "select", "options": choices(e["IoTDevice"].Mode), "default": "SIMULATED"},
                {"name": "hardware_id", "label": "ESP32 MAC / chip id"},
                {"name": "power_source", "label": "Power source", "type": "select", "options": choices(e["IoTDevice"].PowerSource), "default": "SOLAR",
                 "help": "Solar: 6 V panel + charger + 18650 battery (the node saves power automatically when the battery is low)."},
                {"name": "bin", "label": "Assigned bin", "type": "fk", "source": fk("/api/bins/?is_active=true&page_size=200", "code")},
                {"name": "mqtt_username", "label": "MQTT username"}, {"name": "certificate_reference", "label": "Certificate reference"},
                {"name": "is_active", "label": "Active", "type": "bool", "default": True, "edit_only": True},
            ],
            "actions": [
                {"label": "Readings", "icon": "graph-up", "url": "/bins/{bin}/"},
                {"label": "Simulate", "icon": "sliders", "url": "/simulator/?bin={bin}"},
                {"label": "Rotate HTTP key", "icon": "key", "path": "rotate-key", "roles": ADMINS, "kind": "warning", "show_result": "api_key",
                 "confirm": "Generate a new ingest key? The old key stops working immediately."},
                {"label": "Send command", "icon": "send", "path": "command", "roles": ADMINS,
                 "fields": [{"name": "command", "label": "Command", "type": "select", "required": True, "options": [
                     {"value": v, "label": v} for v in ("REPORT_NOW", "TARE", "CALIBRATE", "SET_INTERVAL", "REBOOT")]}]},
            ],
        },
        "readings": {
            "title": "Sensor readings", "icon": "activity", "api": "/api/iot/readings/", "view_roles": SUPERVISORS + [R.MAIN_BIN_MANAGER],
            "columns": [
                {"field": "recorded_at", "label": "Recorded", "type": "datetime"}, {"field": "device_code", "label": "Device"},
                {"field": "bin_code", "label": "Bin", "type": "link", "url": "/bins/{bin}/"}, {"field": "weight_kg", "label": "Weight", "type": "kg"},
                {"field": "distance_cm", "label": "Distance (cm)"}, {"field": "fill_level_percent", "label": "Fill", "type": "progress"},
                {"field": "temperature_c", "label": "Temp °C"}, {"field": "disposition", "label": "Result", "type": "badge"},
                {"field": "issues", "label": "Issues", "type": "list"}, {"field": "source", "label": "Via"},
            ],
            "filters": [{"name": "disposition", "label": "Result", "options": [{"value": v, "label": v} for v in ("ACCEPTED", "FLAGGED", "REJECTED", "OUT_OF_ORDER")]},
                        {"name": "bin__zone", "label": "Zone", "source": fk("/api/zones/?page_size=200")},
                        {"name": "bin__waste_type", "label": "Category", "options": WASTE}],
        },
        "device-events": {
            "title": "Device events", "icon": "broadcast", "api": "/api/iot/events/", "view_roles": SUPERVISORS,
            "columns": [{"field": "created_at", "label": "Time", "type": "datetime"}, {"field": "device_code", "label": "Device"},
                        {"field": "claimed_device_id", "label": "Claimed id"}, {"field": "event_type", "label": "Event", "type": "badge"},
                        {"field": "message", "label": "Message"}, {"field": "resolved_at", "label": "Resolved", "type": "datetime"}],
            "filters": [{"name": "event_type", "label": "Event", "options": [{"value": v, "label": v} for v in
                         ("ONLINE", "OFFLINE", "ALERT", "INVALID_MESSAGE", "ABNORMAL_READING", "AUTH_FAILURE", "COMMAND_SENT", "STATUS")]}],
        },
        # ------------------------------------------------------------ collections
        "collection-requests": {
            "title": "Collection requests", "icon": "clipboard-check", "api": "/api/collections/requests/",
            "view_roles": SUPERVISORS + [R.WASTE_COLLECTOR, R.HOUSEHOLD], "create_roles": SUPERVISORS,
            "columns": [
                {"field": "code", "label": "Request", "type": "link", "url": "/requests/{id}/"}, {"field": "bin_code", "label": "Bin"},
                {"field": "household_name", "label": "Household"}, {"field": "zone_name", "label": "Zone"},
                {"field": "waste_type", "label": "Category", "type": "badge"}, {"field": "fill_level_at_request", "label": "Fill at request", "type": "progress"},
                {"field": "priority", "label": "Priority", "type": "badge"}, {"field": "status", "label": "Status", "type": "badge"},
                {"field": "collector_name", "label": "Collector"}, {"field": "created_at", "label": "Created", "type": "datetime"},
                {"field": "is_delayed", "label": "Delayed", "type": "bool"},
            ],
            "filters": [{"name": "status", "label": "Status", "options": choices(e["CollectionRequest"].Status)}, ZONE_FILTER, WASTE_FILTER,
                        {"name": "priority", "label": "Priority", "options": choices(e["Priority"])}, {"name": "is_delayed", "label": "Delayed", "options": BOOL}],
            "form": [
                {"name": "bin_id", "label": "Household bin", "type": "fk", "source": fk("/api/bins/?category=HOUSEHOLD&is_active=true&page_size=200", "code"), "required": True},
                {"name": "priority", "label": "Priority", "type": "select", "options": choices(e["Priority"]), "default": "NORMAL"},
                {"name": "notes", "label": "Notes", "type": "textarea"},
            ],
            "actions": [
                {"label": "Open", "icon": "box-arrow-up-right", "url": "/requests/{id}/"},
                {"label": "Assign", "icon": "person-check", "path": "assign", "roles": SUPERVISORS, "show_if": {"status": ["PENDING", "ASSIGNED", "ACCEPTED"]},
                 "fields": [{"name": "collector", "label": "Collector", "type": "fk", "required": True,
                             "source": fk("/api/zones/{zone}/collectors/", "name")}]},
                {"label": "Priority", "icon": "flag", "path": "priority", "roles": SUPERVISORS, "show_if": {"status": ["PENDING", "ASSIGNED", "ACCEPTED", "ON_THE_WAY"]},
                 "fields": [{"name": "priority", "label": "Priority", "type": "select", "options": choices(e["Priority"]), "required": True}]},
                {"label": "Complete", "icon": "check2-all", "path": "complete", "roles": SUPERVISORS, "show_if": {"status": ["COLLECTED", "TRANSFERRED"]},
                 "confirm": "Close this request?"},
                {"label": "Cancel", "icon": "x-octagon", "path": "cancel", "kind": "danger", "roles": SUPERVISORS,
                 "show_if": {"status": ["PENDING", "ASSIGNED", "ACCEPTED", "ON_THE_WAY"]}, "fields": [{"name": "reason", "label": "Reason", "required": True}]},
            ],
        },
        "collection-history": {
            "title": "Collection history", "icon": "clock-history", "api": "/api/collections/records/",
            "view_roles": SUPERVISORS + [R.WASTE_COLLECTOR, R.HOUSEHOLD],
            "columns": [
                {"field": "collected_at", "label": "Collected", "type": "datetime"},
                {"field": "request_code", "label": "Request", "type": "link", "url": "/requests/{request}/"},
                {"field": "bin_code", "label": "Bin"}, {"field": "household_name", "label": "Household"},
                {"field": "collector_name", "label": "Collector"}, {"field": "waste_type", "label": "Category", "type": "badge"},
                {"field": "weight_kg", "label": "Weight", "type": "kg"}, {"field": "weight_source", "label": "Weight source"},
                {"field": "transfer_code", "label": "Transfer"}, {"field": "synced_at", "label": "Synced", "type": "datetime"},
            ],
            "filters": [ZONE_FILTER, WASTE_FILTER],
        },
        "schedules": {
            "title": "Collection schedules", "icon": "calendar-week", "api": "/api/collections/schedules/",
            "view_roles": SUPERVISORS + [R.WASTE_COLLECTOR, R.HOUSEHOLD], "create_roles": ADMINS + [R.ZONE_MANAGER], "edit_roles": ADMINS + [R.ZONE_MANAGER],
            "columns": [{"field": "zone_name", "label": "Zone"}, {"field": "weekday_name", "label": "Day"}, {"field": "start_time", "label": "From"},
                        {"field": "end_time", "label": "To"}, {"field": "waste_type", "label": "Category", "type": "badge"},
                        {"field": "is_active", "label": "Active", "type": "bool"}, {"field": "notes", "label": "Notes"}],
            "filters": [ZONE_FILTER, WASTE_FILTER],
            "form": [
                {"name": "zone", "label": "Zone", "type": "fk", "source": fk("/api/zones/?page_size=200"), "required": True},
                {"name": "waste_type", "label": "Category", "type": "select", "options": WASTE, "required": True},
                {"name": "weekday", "label": "Day", "type": "select", "required": True, "options": [
                    {"value": i, "label": d} for i, d in enumerate(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])]},
                {"name": "start_time", "label": "Start", "type": "time", "required": True}, {"name": "end_time", "label": "End", "type": "time", "required": True},
                {"name": "is_active", "label": "Active", "type": "bool", "default": True}, {"name": "notes", "label": "Notes"},
            ],
        },
        "transfers": {
            "title": "Waste transfers", "icon": "arrow-left-right", "api": "/api/transfers/",
            "view_roles": SUPERVISORS + [R.WASTE_COLLECTOR, R.MAIN_BIN_MANAGER],
            "columns": [
                {"field": "code", "label": "Transfer"}, {"field": "transferred_at", "label": "Time", "type": "datetime"},
                {"field": "request_code", "label": "Request"}, {"field": "source_bin_code", "label": "From bin"},
                {"field": "destination_code", "label": "To main bin"}, {"field": "collector_name", "label": "Collector"},
                {"field": "waste_type", "label": "Category", "type": "badge"}, {"field": "weight_kg", "label": "Weight", "type": "kg"},
                {"field": "truck_request_code", "label": "Removed by truck"},
            ],
            "filters": [ZONE_FILTER, WASTE_FILTER],
        },
        "truck-requests": {
            "title": "Main bin truck requests", "icon": "truck", "api": "/api/collections/main-bin-requests/",
            "view_roles": SUPERVISORS + [R.MAIN_BIN_MANAGER, R.DRIVER],
            "columns": [
                {"field": "code", "label": "Request"}, {"field": "main_bin_code", "label": "Main bin"},
                {"field": "collection_point_name", "label": "Collection point"}, {"field": "zone_name", "label": "Zone"},
                {"field": "waste_type", "label": "Category", "type": "badge"}, {"field": "weight_at_request_kg", "label": "Weight", "type": "kg"},
                {"field": "status", "label": "Status", "type": "badge"}, {"field": "vehicle_registration", "label": "Truck"},
                {"field": "driver_name", "label": "Driver"}, {"field": "pickup_weight_kg", "label": "Picked up", "type": "kg"},
                {"field": "destination_name", "label": "Destination"}, {"field": "created_at", "label": "Created", "type": "datetime"},
            ],
            "filters": [{"name": "status", "label": "Status", "options": choices(e["MainBinCollectionRequest"].Status)}, ZONE_FILTER, WASTE_FILTER],
            "actions": [
                {"label": "Request truck", "icon": "megaphone", "path": "request-truck", "roles": [R.MAIN_BIN_MANAGER] + DISPATCH, "show_if": {"status": "PENDING"}},
                {"label": "Assign truck", "icon": "truck", "path": "assign", "roles": DISPATCH, "show_if": {"status": ["TRUCK_REQUESTED", "ASSIGNED"]},
                 "fields": [{"name": "vehicle", "label": "Vehicle", "type": "fk", "required": True, "source": fk("/api/vehicles/?is_active=true&page_size=200", "registration_number")},
                            {"name": "driver", "label": "Driver", "type": "fk", "required": True, "source": fk("/api/drivers/?page_size=200", "name", "user")}]},
                {"label": "Cancel", "icon": "x-octagon", "path": "cancel", "kind": "danger", "roles": DISPATCH + [R.MAIN_BIN_MANAGER],
                 "show_if": {"status": ["PENDING", "TRUCK_REQUESTED", "ASSIGNED", "ACCEPTED", "ON_ROUTE"]},
                 "fields": [{"name": "reason", "label": "Reason", "required": True}]},
            ],
        },
        # ------------------------------------------------------------ billing
        "bills": {
            "title": "Monthly bills", "icon": "receipt", "api": "/api/billing/bills/", "view_roles": SUPERVISORS + [R.HOUSEHOLD],
            "columns": [
                {"field": "code", "label": "Bill"}, {"field": "period_label", "label": "Month"},
                {"field": "household_name", "label": "Household"}, {"field": "zone_name", "label": "Zone"},
                {"field": "amount", "label": "Amount (RWF)", "type": "money"}, {"field": "amount_paid", "label": "Paid (RWF)", "type": "money"},
                {"field": "status", "label": "Status", "type": "badge"}, {"field": "due_date", "label": "Due", "type": "date"},
                {"field": "grace_until", "label": "Alert after", "type": "date"}, {"field": "paid_at", "label": "Paid on", "type": "datetime"},
            ],
            "filters": [{"name": "status", "label": "Status", "options": choices(e["MonthlyBill"].Status)}, ZONE_FILTER,
                        {"name": "household", "label": "Household", "source": fk("/api/households/?page_size=200")}],
            "actions": [
                {"label": "Pay (mobile money)", "icon": "phone", "path": "pay", "roles": [R.HOUSEHOLD], "show_if": {"status": ["UNPAID", "OVERDUE"]},
                 "fields": [{"name": "method", "label": "Method", "type": "select", "required": True, "options": [
                     {"value": "MTN_MOMO", "label": "MTN Mobile Money"}, {"value": "AIRTEL_MONEY", "label": "Airtel Money"}]},
                     {"name": "phone_number", "label": "Mobile number", "required": True, "help": "e.g. 078 123 4567"}]},
                {"label": "Record payment", "icon": "cash-coin", "path": "pay", "roles": SUPERVISORS, "show_if": {"status": ["UNPAID", "OVERDUE"]},
                 "fields": [{"name": "method", "label": "Method", "type": "select", "required": True, "options": [
                     {"value": "CASH", "label": "Cash"}, {"value": "BANK", "label": "Bank transfer"}]},
                     {"name": "reference", "label": "Receipt / reference number"}]},
                {"label": "Waive", "icon": "x-circle", "path": "waive", "kind": "danger", "roles": ADMINS, "show_if": {"status": ["UNPAID", "OVERDUE"]},
                 "fields": [{"name": "reason", "label": "Reason", "required": True}]},
            ],
        },
        "payments": {
            "title": "Payments", "icon": "cash-stack", "api": "/api/billing/payments/", "view_roles": SUPERVISORS + [R.HOUSEHOLD],
            "columns": [
                {"field": "code", "label": "Payment"}, {"field": "paid_at", "label": "Paid on", "type": "datetime"},
                {"field": "period_label", "label": "Month"}, {"field": "household_name", "label": "Household"},
                {"field": "amount", "label": "Amount (RWF)", "type": "money"}, {"field": "method_label", "label": "Method"},
                {"field": "phone_number", "label": "Phone"}, {"field": "reference", "label": "Reference"},
                {"field": "status", "label": "Status", "type": "badge"}, {"field": "recorded_by_name", "label": "Recorded by"},
            ],
            "filters": [{"name": "status", "label": "Status", "options": choices(e["Payment"].Status)},
                        {"name": "method", "label": "Method", "options": choices(e["Payment"].Method)}],
        },
        # ------------------------------------------------------------ fleet
        "vehicles": {
            "title": "Vehicle management", "icon": "truck-front", "api": "/api/vehicles/", "view_roles": SUPERVISORS + [R.DRIVER],
            "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [
                {"field": "code", "label": "ID"}, {"field": "registration_number", "label": "Registration"}, {"field": "vehicle_type", "label": "Type"},
                {"field": "capacity_kg", "label": "Capacity", "type": "kg"}, {"field": "committed_load_kg", "label": "Committed", "type": "kg"},
                {"field": "status", "label": "Status", "type": "badge"}, {"field": "current_driver.name", "label": "Driver"},
                {"field": "home_zone_name", "label": "Home zone"}, {"field": "next_maintenance_date", "label": "Next service", "type": "date"},
            ],
            "filters": [{"name": "status", "label": "Status", "options": choices(e["Vehicle"].Status)}],
            "form": [
                {"name": "registration_number", "label": "Registration number", "required": True},
                {"name": "vehicle_type", "label": "Type", "type": "select", "options": choices(e["Vehicle"].VehicleType)},
                {"name": "capacity_kg", "label": "Capacity (kg)", "type": "decimal", "required": True},
                {"name": "status", "label": "Status", "type": "select", "options": choices(e["Vehicle"].Status), "default": "AVAILABLE"},
                {"name": "home_zone", "label": "Home zone", "type": "fk", "source": fk("/api/zones/?page_size=200")},
                {"name": "gps_device_id", "label": "GPS device id"},
                {"name": "last_maintenance_date", "label": "Last maintenance", "type": "date"},
                {"name": "next_maintenance_date", "label": "Next maintenance", "type": "date"},
                {"name": "maintenance_notes", "label": "Maintenance notes", "type": "textarea"},
            ],
            "actions": [{"label": "Trips", "icon": "signpost-split", "url": "/manage/truck-requests/?vehicle={id}"}],
        },
        "drivers": {
            "title": "Driver management", "icon": "person-vcard", "api": "/api/drivers/", "view_roles": MONITORS, "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [{"field": "name", "label": "Driver"}, {"field": "phone_number", "label": "Phone"}, {"field": "email", "label": "E-mail"},
                        {"field": "license_number", "label": "Licence"}, {"field": "license_expiry", "label": "Licence expiry", "type": "date"},
                        {"field": "vehicle.registration_number", "label": "Vehicle"}, {"field": "is_available", "label": "Available", "type": "bool"},
                        {"field": "account_active", "label": "Account active", "type": "bool"}],
            "form": [
                {"name": "user", "label": "Driver account", "type": "fk", "source": fk("/api/users/?role=DRIVER&page_size=200", "full_name"), "required": True,
                 "help": "Create the user with role Driver first."},
                {"name": "license_number", "label": "Licence number", "required": True},
                {"name": "license_expiry", "label": "Licence expiry", "type": "date"}, {"name": "is_available", "label": "Available", "type": "bool", "default": True},
            ],
        },
        "vehicle-assignments": {
            "title": "Driver ↔ vehicle assignment", "icon": "link-45deg", "api": "/api/vehicle-assignments/", "view_roles": ADMINS, "create_roles": ADMINS,
            "columns": [{"field": "vehicle_registration", "label": "Vehicle"}, {"field": "driver_name", "label": "Driver"},
                        {"field": "starts_at", "label": "From", "type": "datetime"}, {"field": "ends_at", "label": "To", "type": "datetime"},
                        {"field": "is_active", "label": "Active", "type": "bool"}],
            "filters": [{"name": "is_active", "label": "Active", "options": BOOL}],
            "form": [{"name": "vehicle", "label": "Vehicle", "type": "fk", "source": fk("/api/vehicles/?page_size=200", "registration_number"), "required": True},
                     {"name": "driver", "label": "Driver", "type": "fk", "source": fk("/api/drivers/?page_size=200", "name", "user"), "required": True}],
            "actions": [{"label": "End", "icon": "x-circle", "path": "end", "kind": "danger", "roles": ADMINS, "show_if": {"is_active": True}, "confirm": "End this assignment?"}],
        },
        "facilities": {
            "title": "Processing & disposal facilities", "icon": "building", "api": "/api/facilities/", "view_roles": MONITORS, "create_roles": ADMINS, "edit_roles": ADMINS,
            "columns": [{"field": "code", "label": "ID"}, {"field": "name", "label": "Facility"}, {"field": "facility_type", "label": "Type", "type": "badge"},
                        {"field": "accepts_perishable", "label": "Perishable", "type": "bool"}, {"field": "accepts_non_perishable", "label": "Non-perishable", "type": "bool"},
                        {"field": "address_line", "label": "Address"}],
            "form": [{"name": "name", "label": "Name", "required": True},
                     {"name": "facility_type", "label": "Type", "type": "select", "options": choices(e["DisposalFacility"].FacilityType), "required": True},
                     {"name": "accepts_perishable", "label": "Accepts perishable", "type": "bool", "default": True},
                     {"name": "accepts_non_perishable", "label": "Accepts non-perishable", "type": "bool", "default": True},
                     {"name": "address_line", "label": "Address"}, {"name": "latitude", "label": "Latitude", "type": "decimal", "step": "0.000001"},
                     {"name": "longitude", "label": "Longitude", "type": "decimal", "step": "0.000001"}],
        },
        # ------------------------------------------------------------ communication & admin
        "notifications": {
            "title": "Notifications", "icon": "bell", "api": "/api/notifications/", "view_roles": [r for r in R],
            "columns": [{"field": "created_at", "label": "Time", "type": "datetime"}, {"field": "severity", "label": "", "type": "badge"},
                        {"field": "title", "label": "Title"}, {"field": "message", "label": "Message"},
                        {"field": "category", "label": "Category"}, {"field": "is_read", "label": "Read", "type": "bool"}],
            "filters": [{"name": "is_read", "label": "Read", "options": BOOL},
                        {"name": "category", "label": "Category", "options": choices(e["Notification"].Category)}],
            "toolbar": [{"label": "Mark all as read", "icon": "check2-all", "api": "/api/notifications/read-all/"}],
            "actions": [{"label": "Mark read", "icon": "check2", "path": "read", "show_if": {"is_read": False}}],
        },
        "complaints": {
            "title": "Complaints & service requests", "icon": "chat-left-text", "api": "/api/complaints/", "view_roles": [r for r in R],
            "create_roles": [r for r in R],
            "columns": [{"field": "code", "label": "ID"}, {"field": "created_at", "label": "Submitted", "type": "datetime"},
                        {"field": "kind", "label": "Type", "type": "badge"}, {"field": "subject", "label": "Subject"},
                        {"field": "household_name", "label": "Household"}, {"field": "submitted_by_name", "label": "By"},
                        {"field": "status", "label": "Status", "type": "badge"}, {"field": "resolution", "label": "Resolution"}],
            "filters": [{"name": "status", "label": "Status", "options": choices(e["Complaint"].Status)},
                        {"name": "kind", "label": "Type", "options": choices(e["Complaint"].Kind)}],
            "form": [{"name": "kind", "label": "Type", "type": "select", "options": choices(e["Complaint"].Kind), "required": True},
                     {"name": "subject", "label": "Subject", "required": True}, {"name": "description", "label": "Description", "type": "textarea", "required": True},
                     {"name": "bin", "label": "Related bin", "type": "fk", "source": fk("/api/bins/?page_size=200", "code")}],
            "actions": [{"label": "Update", "icon": "pencil-square", "path": "update_status", "roles": SUPERVISORS,
                         "fields": [{"name": "status", "label": "Status", "type": "select", "options": choices(e["Complaint"].Status), "required": True},
                                    {"name": "resolution", "label": "Resolution / reply", "type": "textarea"}]}],
        },
        "audit-logs": {
            "title": "Audit logs", "icon": "shield-lock", "api": "/api/audit-logs/", "view_roles": ADMINS,
            "columns": [{"field": "created_at", "label": "Time", "type": "datetime"}, {"field": "actor_label", "label": "Actor"},
                        {"field": "action", "label": "Action", "type": "badge"}, {"field": "object_type", "label": "Object"},
                        {"field": "object_repr", "label": "Details"}, {"field": "ip_address", "label": "IP"}],
            "filters": [{"name": "object_type", "label": "Object", "options": [{"value": v, "label": v} for v in (
                "User", "Household", "Zone", "Bin", "IoTDevice", "CollectionRequest", "CollectionRecord", "WasteTransfer",
                "MainBinCollectionRequest", "Vehicle", "SystemSetting")]}],
        },
        "settings": {
            "title": "System settings", "icon": "sliders", "api": "/api/settings/", "view_roles": ADMINS,
            "columns": [{"field": "category", "label": "Category", "type": "badge"}, {"field": "key", "label": "Setting"},
                        {"field": "value", "label": "Value"}, {"field": "description", "label": "Description"},
                        {"field": "updated_at", "label": "Updated", "type": "datetime"}],
            "filters": [{"name": "category", "label": "Category", "options": [{"value": v, "label": v.title()} for v in
                         ("thresholds", "validation", "iot", "collections", "notifications")]}],
            "actions": [{"label": "Edit", "icon": "pencil", "method": "PATCH", "path": "", "roles": ADMINS,
                         "fields": [{"name": "value", "label": "New value", "required": True}],
                         "help": "Admins can change thresholds, validation and collection settings; other settings need a Super Admin."}],
        },
    }


def resources_for(user):
    """Resource configs with buttons the user's role is not allowed to use removed."""
    role = user.role
    out = {}
    for slug, cfg in build_resources().items():
        if role not in cfg["view_roles"]:
            continue
        c = dict(cfg)
        c["can_create"] = role in cfg.get("create_roles", [])
        c["can_edit"] = role in cfg.get("edit_roles", [])
        c["actions"] = [a for a in cfg.get("actions", []) if "roles" not in a or role in a["roles"]]
        c["slug"] = slug
        if role == R.HOUSEHOLD and slug == "collection-requests":
            # Households see only the request in progress; finished collections are in "Collection history".
            c["title"] = "Current collection request"
            c["fixed_params"] = {"open": "1"}
            c["filters"] = [f for f in cfg.get("filters", []) if f["name"] not in ("status", "zone", "is_delayed")]
            c["columns"] = [col for col in cfg["columns"] if col["field"] not in ("household_name", "zone_name", "is_delayed")]
            c["empty_message"] = "No collection in progress. Finished collections are listed in Collection history."
            c["footer_link"] = {"label": "Collection history", "url": "/manage/collection-history/"}
        out[slug] = c
    return out
