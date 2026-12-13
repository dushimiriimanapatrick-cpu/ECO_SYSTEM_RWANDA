from django.conf import settings


def navigation(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"APP_NAME": "ECOSMART RWANDA"}
    from apps.notifications.services import unread_count

    from .navigation import nav_for

    return {
        "APP_NAME": "ECOSMART RWANDA",
        "nav_sections": nav_for(user, request.path),
        "unread_notifications": unread_count(user),
        "role_label": user.get_role_display(),
        "DEBUG": settings.DEBUG,
    }
