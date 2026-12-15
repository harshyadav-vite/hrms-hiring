from django.urls import path

from apps.masters import views
from apps.masters.kinds import KINDS

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    # Fixed words before the generic <uuid:id> routes of the same kind.
    path(
        "masters/skills/unlisted",
        views.SkillsUnlistedView.as_view(),
        name="masters:skills-unlisted",
    ),
    path(
        "masters/skills/bulk-create",
        views.SkillsBulkCreateView.as_view(),
        name="masters:skills-bulk-create",
    ),
]
for _slug, _kind in KINDS.items():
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
    if _kind.children is not None:
        company_urlpatterns.append(
            path(
                f"{_base}/<uuid:id>/items",
                views.MasterItemsView.as_view(kind_slug=_slug),
                name=f"masters:{_slug}-items",
            )
        )
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
