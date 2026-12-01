from django.urls import path

from apps.masters import views
from apps.masters.kinds import KINDS

company_urlpatterns: list = []  # mounted at /api/v1/c/<slug:company>/
for _slug in KINDS:
    _base = f"masters/{_slug}"
    company_urlpatterns += [
        path(_base, views.MasterListCreateView.as_view(kind_slug=_slug), name=f"masters:{_slug}"),
        path(
            f"{_base}/export", views.EXPORT_VIEWS[_slug].as_view(), name=f"masters:{_slug}-export"
        ),
        path(
            f"{_base}/bulk/deactivate",
            views.MasterBulkDeactivateView.as_view(kind_slug=_slug),
            name=f"masters:{_slug}-bulk-deactivate",
        ),
        path(
            f"{_base}/bulk/activate",
            views.MasterBulkActivateView.as_view(kind_slug=_slug),
            name=f"masters:{_slug}-bulk-activate",
        ),
        path(
            f"{_base}/<uuid:id>",
            views.MasterDetailView.as_view(kind_slug=_slug),
            name=f"masters:{_slug}-detail",
        ),
        path(
            f"{_base}/<uuid:id>/deactivate",
            views.MasterDeactivateView.as_view(kind_slug=_slug),
            name=f"masters:{_slug}-deactivate",
        ),
        path(
            f"{_base}/<uuid:id>/activate",
            views.MasterActivateView.as_view(kind_slug=_slug),
            name=f"masters:{_slug}-activate",
        ),
    ]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
