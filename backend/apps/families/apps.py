from django.apps import AppConfig


class FamiliesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.families"
    label = "families"

    def ready(self):
        from . import signup_hours  # noqa: F401  (connects signals)
