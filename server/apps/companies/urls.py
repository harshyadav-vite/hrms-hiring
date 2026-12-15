from django.urls import path

from apps.companies import public_views, views, views_admin

company_urlpatterns: list = [
    path("settings", views.SettingsView.as_view(), name="companies:settings"),
    path("settings/logo", views.LogoView.as_view(), name="companies:logo"),
    path("allowed-domains", views.AllowedDomainsView.as_view(), name="companies:allowed-domains"),
    path("allowed-origins", views.AllowedOriginsView.as_view(), name="companies:allowed-origins"),
    path("setup-status", views.SetupStatusView.as_view(), name="companies:setup-status"),
    path("smtp", views.SmtpView.as_view(), name="companies:smtp"),
    path("smtp/test", views.SmtpTestView.as_view(), name="companies:smtp-test"),
    path("senders", views.SenderListView.as_view(), name="companies:senders"),
    path("senders/options", views.SenderOptionsView.as_view(), name="companies:sender-options"),
    path("senders/<uuid:id>", views.SenderDetailView.as_view(), name="companies:sender-detail"),
    path("senders/<uuid:id>/test", views.SenderTestView.as_view(), name="companies:sender-test"),
    path(
        "senders/<uuid:id>/default",
        views.SenderDefaultView.as_view(),
        name="companies:sender-default",
    ),
    path(
        "senders/<uuid:id>/deactivate",
        views.SenderDeactivateView.as_view(),
        name="companies:sender-deactivate",
    ),
    path(
        "senders/<uuid:id>/activate",
        views.SenderActivateView.as_view(),
        name="companies:sender-activate",
    ),
]  # mounted at /api/v1/c/<slug:company>/
global_urlpatterns: list = [
    path(
        "admin/companies", views_admin.CompanyAdminListView.as_view(), name="companies:admin-list"
    ),
    path(
        "admin/companies/check",
        views_admin.CompanyCheckView.as_view(),
        name="companies:admin-check",
    ),
    path(
        "admin/companies/<uuid:id>/deactivate",
        views_admin.CompanyDeactivateView.as_view(),
        name="companies:admin-deactivate",
    ),
    path(
        "admin/companies/<uuid:id>/reactivate",
        views_admin.CompanyReactivateView.as_view(),
        name="companies:admin-reactivate",
    ),
]  # mounted at /api/v1/
public_urlpatterns: list = [
    path(
        "companies/<slug:slug>/logo",
        public_views.PublicLogoView.as_view(),
        name="companies:public-logo",
    ),
]  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
