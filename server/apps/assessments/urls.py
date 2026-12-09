from django.urls import path

from apps.assessments import views

# Staff only. There are deliberately no public patterns: a test fails if one appears (CONTRACTS 6).
company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path(
        "jobs/<uuid:job_id>/assessment",
        views.JobAssessmentView.as_view(),
        name="assessments:assessment",
    ),
    path(
        "jobs/<uuid:job_id>/assessment/files",
        views.JobAssessmentFilesView.as_view(),
        name="assessments:assessment-files",
    ),
    path(
        "jobs/<uuid:job_id>/assessment/files/<uuid:file_id>",
        views.JobAssessmentFileView.as_view(),
        name="assessments:assessment-file",
    ),
    path(
        "applications/<uuid:id>/assessment-result",
        views.ApplicationAssessmentResultView.as_view(),
        name="assessments:application-result",
    ),
    path(
        "interview-batches/<uuid:id>/assessment-results",
        views.BatchAssessmentResultsView.as_view(),
        name="assessments:batch-results",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
