from django.urls import path

from apps.applications import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("applications", views.ApplicationListView.as_view(), name="applications"),
    path("applications/export", views.ApplicationsExport.as_view(), name="applications-export"),
    path(
        "applications/job-options", views.JobOptionsView.as_view(), name="applications-job-options"
    ),
    path(
        "applications/stage-options",
        views.StageOptionsView.as_view(),
        name="applications-stage-options",
    ),
    path("applications/board", views.BoardView.as_view(), name="applications-board"),
    path("applications/bulk/move", views.BulkMoveView.as_view(), name="applications-bulk-move"),
    path(
        "applications/bulk/reject", views.BulkRejectView.as_view(), name="applications-bulk-reject"
    ),
    path("applications/bulk/tag", views.BulkTagView.as_view(), name="applications-bulk-tag"),
    path("applications/<uuid:id>", views.ApplicationDetailView.as_view(), name="application"),
    path(
        "applications/<uuid:id>/answers",
        views.ApplicationAnswersView.as_view(),
        name="application-answers",
    ),
    path(
        "applications/<uuid:id>/unmask-compensation",
        views.UnmaskCompensationView.as_view(),
        name="application-unmask-compensation",
    ),
    path("applications/<uuid:id>/move", views.MoveView.as_view(), name="application-move"),
    path("applications/<uuid:id>/reject", views.RejectView.as_view(), name="application-reject"),
    path("applications/<uuid:id>/restore", views.RestoreView.as_view(), name="application-restore"),
    path("applications/<uuid:id>/notes", views.NotesView.as_view(), name="application-notes"),
    path(
        "applications/<uuid:id>/tags", views.ApplicationTagsView.as_view(), name="application-tags"
    ),
    path(
        "applications/<uuid:id>/tags/<uuid:tag_id>",
        views.ApplicationTagDetailView.as_view(),
        name="application-tag",
    ),
    path("tags", views.TagListView.as_view(), name="tags"),
    path("history/<str:subject_type>/<uuid:id>", views.HistoryView.as_view(), name="history"),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
