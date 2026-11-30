"""Root URLs. Each app exports company/global/public/dev URL lists (CONTRACTS section 2.1)."""

from importlib import import_module

from django.conf import settings
from django.http import JsonResponse
from django.urls import include, path


def healthz(request):
    """Placeholder liveness probe (U01 replaces it)."""
    return JsonResponse({"status": "ok"})


def _collect(attr: str) -> list:
    patterns: list = []
    for name in settings.HRMS_APPS:
        module = import_module(f"apps.{name}.urls")
        patterns.extend(getattr(module, attr, []))
    return patterns


urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("api/v1/c/<slug:company>/", include(_collect("company_urlpatterns"))),
    path("api/v1/public/", include(_collect("public_urlpatterns"))),
]

if settings.ENVIRONMENT in {"dev", "e2e"}:
    urlpatterns.append(path("api/v1/dev/", include(_collect("dev_urlpatterns"))))

# Global patterns last so the more specific prefixes above win.
urlpatterns.append(path("api/v1/", include(_collect("global_urlpatterns"))))
