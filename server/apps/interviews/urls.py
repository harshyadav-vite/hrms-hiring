from django.urls import path

from apps.interviews import public_views, views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("interviews", views.InterviewListView.as_view(), name="interviews:interviews"),
    path(
        "interviews/bulk-schedule",
        views.BulkScheduleView.as_view(),
        name="interviews:bulk-schedule",
    ),
    path(
        "interviews/bulk-schedule/preview",
        views.BulkSchedulePreviewView.as_view(),
        name="interviews:bulk-schedule-preview",
    ),
    path(
        "interviews/<uuid:id>",
        views.InterviewDetailView.as_view(),
        name="interviews:interview",
    ),
    path(
        "interviews/<uuid:id>/postpone",
        views.PostponeView.as_view(),
        name="interviews:interview-postpone",
    ),
    path(
        "interviews/<uuid:id>/cancel",
        views.CancelView.as_view(),
        name="interviews:interview-cancel",
    ),
    path(
        "interviews/<uuid:id>/response",
        views.ResponseView.as_view(),
        name="interviews:interview-response",
    ),
    path(
        "applications/<uuid:id>/interviews",
        views.ScheduleView.as_view(),
        name="interviews:application-interviews",
    ),
    path(
        "interview-batches/<uuid:id>",
        views.BatchDetailView.as_view(),
        name="interviews:batch",
    ),
    path(
        "interviews/<uuid:id>/attendance",
        views.AttendanceView.as_view(),
        name="interviews:interview-attendance",
    ),
    path(
        "interviews/<uuid:id>/packet",
        views.InterviewPacketView.as_view(),
        name="interviews:interview-packet",
    ),
    path(
        "interviews/<uuid:id>/decision",
        views.DecisionView.as_view(),
        name="interviews:interview-decision",
    ),
    path(
        "interviews/<uuid:id>/negotiated-salary",
        views.NegotiatedSalaryForwardView.as_view(),
        name="interviews:interview-negotiated-salary",
    ),
    path(
        "applications/<uuid:id>/packet",
        views.ApplicationPacketView.as_view(),
        name="interviews:application-packet",
    ),
    path(
        "applications/<uuid:id>/negotiated-salary",
        views.NegotiatedSalaryView.as_view(),
        name="interviews:application-negotiated-salary",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = [  # mounted at /api/v1/public/
    path(
        "applications/<str:token>/interviews/<uuid:id>/ics",
        public_views.InterviewIcsView.as_view(),
        name="interviews:public-ics",
    ),
    path(
        "applications/<str:token>/interviews/<uuid:id>/confirm",
        public_views.ConfirmView.as_view(),
        name="interviews:public-confirm",
    ),
    path(
        "applications/<str:token>/interviews/<uuid:id>/decline",
        public_views.DeclineView.as_view(),
        name="interviews:public-decline",
    ),
]
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
