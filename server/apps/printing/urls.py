from django.urls import path

from apps.printing import views

# Staff only. There are deliberately no public patterns: nothing printed is ever candidate-facing.
company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path(
        "applications/<uuid:id>/print-sheet",
        views.ApplicationPrintSheetView.as_view(),
        name="printing:application-sheet",
    ),
    path(
        "interview-batches/<uuid:id>/print-sheets",
        views.BatchPrintSheetsView.as_view(),
        name="printing:batch-sheets",
    ),
    path(
        "interview-batches/<uuid:id>/resumes.pdf",
        views.BatchResumesPdfView.as_view(),
        name="printing:batch-resumes",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
