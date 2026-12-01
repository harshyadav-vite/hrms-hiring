from django.urls import path

from apps.messaging import views_templates

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("email-templates", views_templates.TemplateListView.as_view(), name="messaging:templates"),
    path(
        "email-templates/<slug:email_type>",
        views_templates.TemplateDetailView.as_view(),
        name="messaging:template",
    ),
    path(
        "email-templates/<slug:email_type>/preview",
        views_templates.TemplatePreviewView.as_view(),
        name="messaging:template-preview",
    ),
    path(
        "email-templates/<slug:email_type>/test-send",
        views_templates.TemplateTestSendView.as_view(),
        name="messaging:template-test-send",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
