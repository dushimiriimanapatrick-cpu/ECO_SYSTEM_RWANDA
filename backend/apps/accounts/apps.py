from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "apps.accounts"
    verbose_name = "Accounts"

    def ready(self):
        from django.contrib.auth.models import AnonymousUser

        from . import signals  # noqa: F401

        # Anonymous users have no role: every scoping function then returns nothing.
        AnonymousUser.role = None
        AnonymousUser.is_super_admin = False
        AnonymousUser.is_admin_role = False
        AnonymousUser.is_monitor_role = False
        AnonymousUser.display_name = "Anonymous"
