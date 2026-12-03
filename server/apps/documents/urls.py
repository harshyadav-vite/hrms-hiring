from django.urls import path

from apps.documents import request_views, views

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
    path(
        "applications/<uuid:id>/document-request/eligibility",
        request_views.EligibilityView.as_view(),
        name="documents:eligibility",
    ),
    path(
        "applications/<uuid:id>/document-requests",
        request_views.RequestCreateView.as_view(),
        name="documents:request-create",
    ),
    path(
        "applications/document-requests/bulk",
        request_views.RequestBulkView.as_view(),
        name="documents:request-bulk",
    ),
    path(
        "applications/<uuid:id>/document-request",
        request_views.CurrentRequestView.as_view(),
        name="documents:request-current",
    ),
    path(
        "document-submissions/<uuid:id>/verify",
        request_views.VerifyItemView.as_view(),
        name="documents:item-verify",
    ),
    path(
        "document-submissions/<uuid:id>/send-back",
        request_views.SendBackItemView.as_view(),
        name="documents:item-send-back",
    ),
    path(
        "document-requests/<uuid:id>/return",
        request_views.ReturnRequestView.as_view(),
        name="documents:request-return",
    ),
    path(
        "document-requests/<uuid:id>/cancel",
        request_views.CancelRequestView.as_view(),
        name="documents:request-cancel",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
