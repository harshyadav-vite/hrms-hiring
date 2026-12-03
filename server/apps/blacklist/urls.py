from django.urls import path

from apps.blacklist import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("blacklist", views.BlacklistListCreateView.as_view(), name="blacklist:list"),
    path("blacklist/export", views.BlacklistExport.as_view(), name="blacklist:export"),
    path(
        "blacklist/bulk/remove",
        views.BlacklistBulkRemoveView.as_view(),
        name="blacklist:bulk-remove",
    ),
    path(
        "blacklist/<uuid:id>/remove", views.BlacklistRemoveView.as_view(), name="blacklist:remove"
    ),
    path(
        "blacklist/<uuid:id>/open-applications",
        views.BlacklistOpenApplicationsView.as_view(),
        name="blacklist:open-applications",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
