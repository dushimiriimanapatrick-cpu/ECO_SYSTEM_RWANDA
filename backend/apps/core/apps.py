from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    verbose_name = "Core"

    def ready(self):
        from .scheduler import start

        start()  # automatic workflow checks every minute (runserver / ECOSMART_SCHEDULER=1)
