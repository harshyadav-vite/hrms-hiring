from importlib import import_module
from importlib.util import find_spec

from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    name = "apps.documents"
    label = "documents"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        if find_spec(f"{self.name}.registrations") is not None:
            import_module(f"{self.name}.registrations")
