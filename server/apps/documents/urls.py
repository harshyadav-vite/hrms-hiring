from django.urls import path

from apps.documents import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path(
        "jobs/<uuid:job_id>/document-checklist",
        views.JobChecklistView.as_view(),
        name="documents:job-checklist",
    ),
    path(
        "checklist-templates",
        views.ChecklistTemplateListCreateView.as_view(),
        name="documents:checklist-templates",
    ),
    path(
        "checklist-templates/<uuid:template_id>",
        views.ChecklistTemplateDetailView.as_view(),
        name="documents:checklist-template",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
