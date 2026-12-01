from django.urls import path

from apps.ops import views

company_urlpatterns: list = []  # mounted at /api/v1/c/<slug:company>/
global_urlpatterns: list = [
    path("admin/health", views.HealthView.as_view(), name="ops:health"),
    path("admin/job-runs", views.JobRunListView.as_view(), name="ops:job-runs"),
    path("admin/failed-jobs", views.FailedJobListView.as_view(), name="ops:failed-jobs"),
    path(
        "admin/failed-jobs/<uuid:id>/retry",
        views.FailedJobRetryView.as_view(),
        name="ops:failed-job-retry",
    ),
    path(
        "admin/failed-jobs/<uuid:id>/resolve",
        views.FailedJobResolveView.as_view(),
        name="ops:failed-job-resolve",
    ),
    path("admin/backups", views.BackupListView.as_view(), name="ops:backups"),
    path("admin/events", views.EventListView.as_view(), name="ops:events"),
    path("admin/events/export", views.EventExportView.as_view(), name="ops:events-export"),
]  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
