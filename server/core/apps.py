from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"
    label = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from core.logging import configure_logging

        configure_logging()
        # Fail at startup, not on the first request, if any app declares permissions badly.
        from core.permissions import registry

        registry.reload()
        import core.jobs  # noqa: F401  (connects the Celery signal handlers)
        from core.exporter import register_export_access

        register_export_access()

        from django.conf import settings

        if "drf_spectacular" in settings.INSTALLED_APPS:  # development only (C16)
            import core.schema  # noqa: F401
