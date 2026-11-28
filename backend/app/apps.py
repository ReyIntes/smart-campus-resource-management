from django.apps import AppConfig


class AppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "app"
    label = "app"
    verbose_name = "Smart Campus Resource & Facility Management"

    def ready(self):
        from . import signals  # noqa: F401  (registers auth audit signals)
