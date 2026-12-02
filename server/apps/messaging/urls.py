from django.urls import path

from apps.messaging import views_log, views_templates, views_whatsapp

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
    path("outbound-messages", views_log.MessageListView.as_view(), name="messaging:log"),
    path(
        "outbound-messages/export",
        views_log.MessageExportView.as_view(),
        name="messaging:log-export",
    ),
    path(
        "outbound-messages/<uuid:id>",
        views_log.MessageDetailView.as_view(),
        name="messaging:message",
    ),
    path(
        "outbound-messages/<uuid:id>/resend",
        views_log.MessageResendView.as_view(),
        name="messaging:message-resend",
    ),
    path(
        "applications/<uuid:id>/messages",
        views_log.ApplicationMessagesView.as_view(),
        name="messaging:application-messages",
    ),
    path("messages/summary", views_log.MessageSummaryView.as_view(), name="messaging:summary"),
    path("whatsapp", views_whatsapp.WhatsAppSettingsView.as_view(), name="messaging:whatsapp"),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = [  # mounted at /api/v1/public/
    path(
        "webhooks/whatsapp/<slug:provider>",
        views_whatsapp.WhatsAppWebhookView.as_view(),
        name="messaging:whatsapp-webhook",
    ),
]
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
