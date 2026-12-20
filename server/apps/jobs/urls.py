from django.urls import path

from apps.jobs import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("jobs", views.JobListCreateView.as_view(), name="jobs:job-list"),
    path("jobs/export", views.JobsExport.as_view(), name="jobs:job-export"),
    path(
        "jobs/eligible-requisitions",
        views.EligibleRequisitionsView.as_view(),
        name="jobs:eligible-requisitions",
    ),
    path(
        "settings/rehire-defaults",
        views.RehireDefaultsView.as_view(),
        name="jobs:rehire-defaults",
    ),
    path("jobs/people", views.PeopleView.as_view(), name="jobs:people"),
    path("jobs/bulk/close", views.BulkCloseView.as_view(), name="jobs:bulk-close"),
    path("jobs/bulk/pause", views.BulkPauseView.as_view(), name="jobs:bulk-pause"),
    path("jobs/<uuid:id>", views.JobDetailView.as_view(), name="jobs:job-detail"),
    path("jobs/<uuid:id>/panel", views.JobPanelView.as_view(), name="jobs:job-panel"),
    path("jobs/<uuid:id>/settings", views.JobSettingsView.as_view(), name="jobs:job-settings"),
    path("jobs/<uuid:id>/clone", views.JobCloneView.as_view(), name="jobs:job-clone"),
    path("jobs/<uuid:id>/qr/png", views.JobQrPngView.as_view(), name="jobs:job-qr-png"),
    path("jobs/<uuid:id>/qr/svg", views.JobQrSvgView.as_view(), name="jobs:job-qr-svg"),
    path("jobs/<uuid:id>/reviews", views.JobReviewsView.as_view(), name="jobs:job-reviews"),
    path(
        "jobs/<uuid:id>/submit-review",
        views.SubmitReviewView.as_view(),
        name="jobs:job-submit-review",
    ),
    path("jobs/<uuid:id>/approve", views.ApproveView.as_view(), name="jobs:job-approve"),
    path("jobs/<uuid:id>/send-back", views.SendBackView.as_view(), name="jobs:job-send-back"),
    path("jobs/<uuid:id>/publish", views.PublishView.as_view(), name="jobs:job-publish"),
    path("jobs/<uuid:id>/pause", views.PauseView.as_view(), name="jobs:job-pause"),
    path("jobs/<uuid:id>/resume", views.ResumeView.as_view(), name="jobs:job-resume"),
    path("jobs/<uuid:id>/close", views.CloseView.as_view(), name="jobs:job-close"),
    path("jobs/<uuid:id>/reopen", views.ReopenView.as_view(), name="jobs:job-reopen"),
    path("jobs/<uuid:id>/archive", views.ArchiveView.as_view(), name="jobs:job-archive"),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
