from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.models import Role
from apps.audit.services import audit
from apps.core import scoping
from apps.reports import services as reports

from .resources import SUPERVISORS, build_resources, resources_for


class LoginView(auth_views.LoginView):
    template_name = "dashboard/login.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        audit("auth.web_login", actor=form.get_user())
        return response

    def form_invalid(self, form):
        audit("auth.web_login_failed", actor_label=str(form.data.get("username", ""))[:150])
        return super().form_invalid(form)


def _require(request, roles):
    if request.user.role not in roles:
        raise PermissionDenied


@login_required
def home(request):
    user = request.user
    ctx = {"page_title": "Dashboard"}
    if user.is_monitor_role or user.role == Role.ZONE_MANAGER:
        zones = scoping.zone_ids_for(user)
        ctx["kpis"] = reports.dashboard_kpis(zones)
        ctx["zones"] = scoping.zones(user)
        ctx["view"] = {Role.PLATFORM_STAFF: "staff", Role.ZONE_MANAGER: "zone"}.get(user.role, "admin")
        from apps.households.models import HouseholdRegistration

        pending = HouseholdRegistration.objects.filter(status=HouseholdRegistration.Status.PENDING)
        ctx["pending_registrations"] = pending.count() if user.is_monitor_role else pending.filter(zone_id__in=zones or []).count()
        if user.is_monitor_role:  # collectors must have a working zone (location) to receive bins
            from apps.accounts.models import User

            ctx["collectors_without_zone"] = list(User.objects.filter(role=Role.WASTE_COLLECTOR, is_active=True)
                                                  .exclude(zone_assignments__is_active=True).order_by("username")[:10])
        template = "dashboard/home.html"
    else:
        ctx["view"] = user.role.lower()
        template = "dashboard/home_field.html"
    return render(request, template, ctx)


@login_required
def resource(request, slug):
    config = resources_for(request.user).get(slug)
    if config is None:
        if slug in build_resources():
            raise PermissionDenied
        raise Http404
    geography = ["provinces", "districts", "sectors", "cells", "villages"] if slug in {"provinces", "districts", "sectors", "cells", "villages"} else []
    return render(request, "dashboard/resource.html", {"page_title": config["title"], "config": config, "geography": geography, "slug": slug})


@login_required
def resource_pdf(request, slug):
    """The table of /manage/<slug>/ as a printable PDF (same filters and search, all pages)."""
    from .export import resource_pdf as export_pdf

    config = resources_for(request.user).get(slug)
    if config is None:
        if slug in build_resources():
            raise PermissionDenied
        raise Http404
    audit("export.pdf", actor=request.user, changes={"table": slug})
    return export_pdf(request, slug, config)


@login_required
def iot_monitor(request):
    _require(request, SUPERVISORS + [Role.MAIN_BIN_MANAGER])
    return render(request, "dashboard/iot_monitor.html", {
        "page_title": "IoT monitoring", "zones": scoping.zones(request.user), "can_simulate": request.user.role in SUPERVISORS,
        "can_set_led": request.user.is_admin_role,
    })


@login_required
def simulator(request):
    """Sensor simulator: send test readings through the real ingest pipeline (no hardware needed)."""
    _require(request, SUPERVISORS)
    from apps.core.models import get_setting

    return render(request, "dashboard/simulator.html", {
        "page_title": "Sensor simulator", "zones": scoping.zones(request.user), "enabled": get_setting("iot.simulator_enabled"),
        "preselect": request.GET.get("bin", ""),
    })


@login_required
def bin_detail(request, pk):
    bin_obj = get_object_or_404(scoping.bins(request.user), pk=pk)
    device = bin_obj.device
    events = device.events.all()[:15] if device and (request.user.is_monitor_role or request.user.role in (Role.ZONE_MANAGER, Role.MAIN_BIN_MANAGER)) else []
    return render(request, "dashboard/bin_detail.html", {"page_title": f"Bin {bin_obj.code}", "bin": bin_obj, "device": device, "events": events})


@login_required
def request_detail(request, pk):
    req = get_object_or_404(scoping.collection_requests(request.user).prefetch_related("tasks__collector"), pk=pk)
    config = resources_for(request.user).get("collection-requests", {})
    record = getattr(req, "record", None)
    transfer = getattr(record, "transfer", None) if record else None
    timeline = [
        ("Created", req.created_at, "plus-circle"), ("Assigned", req.assigned_at, "person-check"), ("Accepted", req.accepted_at, "hand-thumbs-up"),
        ("On the way", req.started_at, "geo"), ("Collected", req.collected_at, "basket"), ("Transferred", req.transferred_at, "arrow-left-right"),
        ("Completed", req.completed_at, "check2-all"), ("Cancelled", req.cancelled_at, "x-octagon"),
    ]
    return render(request, "dashboard/request_detail.html", {
        "page_title": f"Request {req.code}", "req": req, "record": record, "transfer": transfer,
        "timeline": [t for t in timeline if t[1]], "actions": config.get("actions", []),
    })


@login_required
def map_view(request):
    return render(request, "dashboard/map.html", {"page_title": "Map", "zones": scoping.zones(request.user)})


@login_required
def analytics(request):
    _require(request, SUPERVISORS)
    return render(request, "dashboard/analytics.html", {"page_title": "Analytics", "zones": scoping.zones(request.user)})


@login_required
def reports_view(request):
    _require(request, SUPERVISORS)
    from apps.accounts.models import User

    collectors = User.objects.filter(role=Role.WASTE_COLLECTOR, is_active=True)
    return render(request, "dashboard/reports.html", {
        "page_title": "Reports", "zones": scoping.zones(request.user), "collectors": collectors,
        "vehicles": scoping.vehicles(request.user),
    })


@login_required
def profile(request):
    if request.method == "POST":
        user = request.user
        for field in ("first_name", "last_name", "email", "phone_number"):
            if field in request.POST:
                setattr(user, field, request.POST[field].strip()[:150])
        user.save()
        p = user.profile
        p.receive_email_notifications = "receive_email_notifications" in request.POST
        p.receive_push_notifications = "receive_push_notifications" in request.POST
        if user.role in (Role.WASTE_COLLECTOR, Role.DRIVER):
            p.location_sharing_enabled = "location_sharing_enabled" in request.POST
        p.save()
        audit("user.profile_updated", actor=user)
        messages.success(request, "Profile updated.")
        return redirect("dashboard:profile")
    return render(request, "dashboard/profile.html", {"page_title": "My profile"})


def logout_view(request):
    from django.contrib.auth import logout

    if request.method == "POST":
        if request.user.is_authenticated:
            audit("auth.web_logout", actor=request.user)
        logout(request)
    return redirect("dashboard:login")


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "dashboard/password_change.html"

    def get_success_url(self):
        from django.urls import reverse

        return reverse("dashboard:home")

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.user.must_change_password = False
        self.request.user.save(update_fields=["must_change_password"])
        audit("auth.password_changed", actor=self.request.user)
        messages.success(self.request, "Password updated.")
        return response
