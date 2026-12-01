"""``core`` mounts like an app (CONTRACTS section 2.1): file endpoints, generic import endpoints."""

from django.urls import path

from core import file_views, import_views

IMPORT_ACTIONS = [
    ("schema", "Schema"),
    ("template", "Template"),
    ("parse", "Parse"),
    ("validate", "Validate"),
    ("commit", "Commit"),
]

company_urlpatterns: list = [
    path(
        "documents/<uuid:id>/view", file_views.DocumentViewView.as_view(), name="core:document-view"
    ),
    path(
        "documents/<uuid:id>/download",
        file_views.DocumentDownloadView.as_view(),
        name="core:document-download",
    ),
    path(
        "documents/<uuid:id>/printed",
        file_views.DocumentPrintedView.as_view(),
        name="core:document-printed",
    ),
    *[
        path(
            f"imports/<slug:entity>/{action}",
            getattr(import_views, f"Company{name}").as_view(),
            name=f"core:import-{action}",
        )
        for action, name in IMPORT_ACTIONS
    ],
]  # mounted at /api/v1/c/<slug:company>/
global_urlpatterns: list = [
    path(
        f"imports/<slug:entity>/{action}",
        getattr(import_views, f"Global{name}").as_view(),
        name=f"core:global-import-{action}",
    )
    for action, name in IMPORT_ACTIONS
]  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
