from django.urls import path

from apps.offers import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("offer-templates", views.TemplateListCreateView.as_view(), name="offers:templates"),
    path(
        "offer-templates/fields", views.TemplateFieldsView.as_view(), name="offers:template-fields"
    ),
    path("offer-templates/<uuid:id>", views.TemplateDetailView.as_view(), name="offers:template"),
    path(
        "offer-templates/<uuid:id>/check",
        views.TemplateCheckView.as_view(),
        name="offers:template-check",
    ),
    path(
        "offer-templates/<uuid:id>/preview",
        views.TemplatePreviewView.as_view(),
        name="offers:template-preview",
    ),
    path(
        "jobs/<uuid:job_id>/offer-template",
        views.JobOfferTemplateView.as_view(),
        name="offers:job-template",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
# Staff only so far. U27 adds the candidate's own letter here (never a template).
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
