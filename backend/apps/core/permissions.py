from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.accounts.models import ADMIN_ROLES, MONITOR_ROLES, Role


def has_role(user, *roles):
    return bool(user and user.is_authenticated and user.is_active and user.role in roles)


class HasRole(BasePermission):
    """Usage: ``permission_classes = [HasRole.of(Role.ADMIN, Role.SUPER_ADMIN)]``."""

    roles = ()

    @classmethod
    def of(cls, *roles):
        return type(f"HasRole_{'_'.join(roles)}", (cls,), {"roles": tuple(roles)})

    def has_permission(self, request, view):
        return has_role(request.user, *self.roles)


class IsAdminRole(BasePermission):
    def has_permission(self, request, view):
        return has_role(request.user, *ADMIN_ROLES)


class IsMonitorRole(BasePermission):
    def has_permission(self, request, view):
        return has_role(request.user, *MONITOR_ROLES)


class ReadScopedWriteAdmin(BasePermission):
    """Any authenticated user may read (querysets are scoped); only admins may write."""

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in SAFE_METHODS:
            return True
        return has_role(request.user, *ADMIN_ROLES)


class ReadScopedWriteRoles(BasePermission):
    """Read for any authenticated user (scoped); write only for ``write_roles`` on the view."""

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in SAFE_METHODS:
            return True
        return has_role(request.user, *getattr(view, "write_roles", ADMIN_ROLES))


SUPERVISOR_ROLES = (Role.SUPER_ADMIN, Role.ADMIN, Role.PLATFORM_STAFF, Role.ZONE_MANAGER)
DISPATCH_ROLES = (Role.SUPER_ADMIN, Role.ADMIN, Role.PLATFORM_STAFF)
