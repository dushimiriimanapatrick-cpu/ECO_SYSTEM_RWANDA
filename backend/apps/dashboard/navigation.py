"""Role-based sidebar navigation."""
from apps.accounts.models import Role as R

from .resources import ADMINS, MONITORS, SUPERVISORS

ALL = [r for r in R]

NAV = [
    ("Overview", [
        ("Dashboard", "dashboard:home", {}, "speedometer2", ALL),
        ("IoT monitoring", "dashboard:iot", {}, "broadcast-pin", SUPERVISORS + [R.MAIN_BIN_MANAGER]),
        ("Sensor simulator", "dashboard:simulator", {}, "sliders", SUPERVISORS),
        ("Map", "dashboard:map", {}, "map", SUPERVISORS + [R.WASTE_COLLECTOR, R.MAIN_BIN_MANAGER, R.DRIVER, R.HOUSEHOLD]),
        ("Analytics", "dashboard:analytics", {}, "bar-chart-line", SUPERVISORS),
        ("Reports", "dashboard:reports", {}, "file-earmark-bar-graph", SUPERVISORS),
    ]),
    ("Operations", [
        ("Collection requests", "dashboard:resource", {"slug": "collection-requests"}, "clipboard-check", SUPERVISORS + [R.WASTE_COLLECTOR, R.HOUSEHOLD]),
        ("Collection history", "dashboard:resource", {"slug": "collection-history"}, "clock-history", SUPERVISORS + [R.WASTE_COLLECTOR, R.HOUSEHOLD]),
        ("Waste transfers", "dashboard:resource", {"slug": "transfers"}, "arrow-left-right", SUPERVISORS + [R.WASTE_COLLECTOR, R.MAIN_BIN_MANAGER]),
        ("Truck requests", "dashboard:resource", {"slug": "truck-requests"}, "truck", SUPERVISORS + [R.MAIN_BIN_MANAGER, R.DRIVER]),
        ("Schedules", "dashboard:resource", {"slug": "schedules"}, "calendar-week", SUPERVISORS + [R.WASTE_COLLECTOR, R.HOUSEHOLD]),
        ("Service requests", "dashboard:resource", {"slug": "complaints"}, "chat-left-text", ALL),
    ]),
    ("Billing", [
        ("Monthly bills", "dashboard:resource", {"slug": "bills"}, "receipt", SUPERVISORS + [R.HOUSEHOLD]),
        ("Payments", "dashboard:resource", {"slug": "payments"}, "cash-stack", SUPERVISORS + [R.HOUSEHOLD]),
    ]),
    ("Bins & IoT", [
        ("Household bins", "dashboard:resource", {"slug": "bins"}, "trash3", SUPERVISORS + [R.HOUSEHOLD]),
        ("Main bins", "dashboard:resource", {"slug": "main-bins"}, "box-seam", SUPERVISORS + [R.MAIN_BIN_MANAGER, R.WASTE_COLLECTOR]),
        ("Collection points", "dashboard:resource", {"slug": "collection-points"}, "pin-map", SUPERVISORS + [R.MAIN_BIN_MANAGER]),
        ("IoT devices", "dashboard:resource", {"slug": "devices"}, "cpu", SUPERVISORS + [R.MAIN_BIN_MANAGER]),
        ("Sensor readings", "dashboard:resource", {"slug": "readings"}, "activity", SUPERVISORS + [R.MAIN_BIN_MANAGER]),
        ("Device events", "dashboard:resource", {"slug": "device-events"}, "exclamation-diamond", SUPERVISORS),
    ]),
    ("Registry", [
        ("Households", "dashboard:resource", {"slug": "households"}, "house-door", SUPERVISORS + [R.WASTE_COLLECTOR]),
        ("Household registrations", "dashboard:resource", {"slug": "household-registrations"}, "person-plus", SUPERVISORS),
        ("Household accounts", "dashboard:resource", {"slug": "household-members"}, "person-badge", ADMINS),
        ("Zones", "dashboard:resource", {"slug": "zones"}, "geo-alt", SUPERVISORS),
        ("Zone assignment", "dashboard:resource", {"slug": "zone-assignments"}, "diagram-3", ADMINS),
        ("Geography", "dashboard:resource", {"slug": "villages"}, "globe-africa", MONITORS),
    ]),
    ("Fleet", [
        ("Vehicles", "dashboard:resource", {"slug": "vehicles"}, "truck-front", SUPERVISORS + [R.DRIVER]),
        ("Drivers", "dashboard:resource", {"slug": "drivers"}, "person-vcard", MONITORS),
        ("Vehicle assignment", "dashboard:resource", {"slug": "vehicle-assignments"}, "link-45deg", ADMINS),
        ("Facilities", "dashboard:resource", {"slug": "facilities"}, "building", MONITORS),
    ]),
    ("Administration", [
        ("Users", "dashboard:resource", {"slug": "users"}, "people", SUPERVISORS),
        ("Audit logs", "dashboard:resource", {"slug": "audit-logs"}, "shield-lock", ADMINS),
        ("System settings", "dashboard:resource", {"slug": "settings"}, "sliders", ADMINS),
        ("API documentation", "api-docs", {}, "code-slash", ADMINS),
    ]),
]


def nav_for(user, current_path):
    from django.urls import reverse

    sections = []
    for title, items in NAV:
        visible = []
        for label, url_name, kwargs, icon, roles in items:
            if user.role not in roles:
                continue
            url = reverse(url_name, kwargs=kwargs)
            if user.role == R.HOUSEHOLD and kwargs.get("slug") == "collection-requests":
                label = "Current request"  # households: only the collection in progress (history is separate)
            visible.append({"label": label, "url": url, "icon": icon, "active": current_path == url or (url != "/" and current_path.startswith(url))})
        if visible:
            sections.append({"title": title, "items": visible})
    return sections
