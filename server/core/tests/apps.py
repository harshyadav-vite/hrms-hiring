from django.apps import AppConfig


class CoreTestsConfig(AppConfig):
    """Test-only app holding a model that exercises BaseModel, filters and pagination."""

    name = "core.tests"
    label = "core_tests"
    default_auto_field = "django.db.models.BigAutoField"
