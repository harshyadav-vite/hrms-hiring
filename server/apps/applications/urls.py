from django.urls import path

from apps.applications import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("applications", views.ApplicationListView.as_view(), name="applications:applications"),
    path(
        "applications/export",
        views.ApplicationsExport.as_view(),
        name="applications:applications-export",
    ),
    path(
        "applications/job-options",
        views.JobOptionsView.as_view(),
        name="applications:applications-job-options",
    ),
    path(
        "applications/stage-options",
        views.StageOptionsView.as_view(),
        name="applications:applications-stage-options",
    ),
    path(
        "applications/stage-counts/<uuid:job_id>",
        views.StageCountsView.as_view(),
        name="applications:applications-stage-counts",
    ),
    path(
        "applications/board/<uuid:job_id>",
        views.BoardView.as_view(),
        name="applications:applications-board",
    ),
    path(
        "applications/bulk/move",
        views.BulkMoveView.as_view(),
        name="applications:applications-bulk-move",
    ),
    path(
        "applications/bulk/reject",
        views.BulkRejectView.as_view(),
        name="applications:applications-bulk-reject",
    ),
    path(
        "applications/bulk/tag",
        views.BulkTagView.as_view(),
        name="applications:applications-bulk-tag",
    ),
    path(
        "applications/<uuid:id>",
        views.ApplicationDetailView.as_view(),
        name="applications:application",
    ),
    path(
        "applications/<uuid:id>/answers",
        views.ApplicationAnswersView.as_view(),
        name="applications:application-answers",
    ),
    path(
        "applications/<uuid:id>/other-applications",
        views.OtherApplicationsView.as_view(),
        name="applications:application-other-applications",
    ),
    path(
        "applications/<uuid:id>/unmask-compensation",
        views.UnmaskCompensationView.as_view(),
        name="applications:application-unmask-compensation",
    ),
    path(
        "applications/<uuid:id>/move",
        views.MoveView.as_view(),
        name="applications:application-move",
    ),
    path(
        "applications/<uuid:id>/reject",
        views.RejectView.as_view(),
        name="applications:application-reject",
    ),
    path(
        "applications/<uuid:id>/restore",
        views.RestoreView.as_view(),
        name="applications:application-restore",
    ),
    path(
        "applications/<uuid:id>/notes",
        views.NotesView.as_view(),
        name="applications:application-notes",
    ),
    path(
        "applications/<uuid:id>/tags",
        views.ApplicationTagsView.as_view(),
        name="applications:application-tags",
    ),
    path(
        "applications/<uuid:id>/tags/<uuid:tag_id>",
        views.ApplicationTagDetailView.as_view(),
        name="applications:application-tag",
    ),
    path("tags", views.TagListView.as_view(), name="applications:tags"),
    path("tags/admin", views.TagAdminListView.as_view(), name="applications:tags-admin"),
    path("tags/<uuid:id>", views.TagDetailView.as_view(), name="applications:tag-detail"),
    path("tags/<uuid:id>/merge", views.TagMergeView.as_view(), name="applications:tag-merge"),
    path(
        "tags/<uuid:id>/deactivate",
        views.TagDeactivateView.as_view(),
        name="applications:tag-deactivate",
    ),
    path(
        "tags/<uuid:id>/activate",
        views.TagActivateView.as_view(),
        name="applications:tag-activate",
    ),
    path(
        "history/<str:subject_type>/<uuid:id>",
        views.HistoryView.as_view(),
        name="applications:history",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
