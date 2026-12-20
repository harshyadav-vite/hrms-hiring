from django.urls import path

from apps.forms import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("jobs/<uuid:job_id>/form/draft", views.FormDraftView.as_view(), name="forms:draft"),
    path(
        "jobs/<uuid:job_id>/form/draft/from-template",
        views.FormFromTemplateView.as_view(),
        name="forms:draft-from-template",
    ),
    path("jobs/<uuid:job_id>/form/publish", views.FormPublishView.as_view(), name="forms:publish"),
    path(
        "settings/rehire-defaults/standard-form",
        views.RehireStandardFormView.as_view(),
        name="forms:rehire-standard-form",
    ),
    path("form-templates", views.FormTemplateListCreateView.as_view(), name="forms:templates"),
    path(
        "form-templates/<uuid:template_id>",
        views.FormTemplateDetailView.as_view(),
        name="forms:template",
    ),
    path(
        "form-imports/template",
        views.FormImportTemplateView.as_view(),
        name="forms:import-template",
    ),
    path("form-imports/parse", views.FormImportParseView.as_view(), name="forms:import-parse"),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
