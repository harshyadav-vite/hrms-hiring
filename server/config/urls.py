"""Root URLs. Each app exports company/global/public/dev URL lists (CONTRACTS section 2.1).

``core`` is mounted like an app (its ``urls`` module lives at ``core.urls``). Nobody edits this file
to add routes: add them to the app's ``urls.py``.
"""

from importlib import import_module

from django.conf import settings
from django.urls import include, path

from core.health import healthz, readyz

handler404 = "core.errors.handler.not_found_view"
handler500 = "core.errors.handler.server_error_view"


def _collect(attr: str) -> list:
    patterns: list = []
    for module_name in ["core.urls", *[f"apps.{name}.urls" for name in settings.HRMS_APPS]]:
        module = import_module(module_name)
        patterns.extend(getattr(module, attr, []))
    return patterns


urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("readyz", readyz, name="readyz"),
    path("api/v1/c/<slug:company>/", include(_collect("company_urlpatterns"))),
    path("api/v1/public/", include(_collect("public_urlpatterns"))),
]

if settings.ENVIRONMENT in {"dev", "e2e"}:
    urlpatterns.append(path("api/v1/dev/", include(_collect("dev_urlpatterns"))))

# OpenAPI schema and docs: dev only (C16). drf_spectacular is installed by dev.py alone.
if settings.ENVIRONMENT == "dev" and "drf_spectacular" in settings.INSTALLED_APPS:
    from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

    urlpatterns += [
        path("api/schema", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    ]

# Global patterns last so the more specific prefixes above win.
urlpatterns.append(path("api/v1/", include(_collect("global_urlpatterns"))))
