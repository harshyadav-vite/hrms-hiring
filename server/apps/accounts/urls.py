from django.urls import path

from apps.accounts import views

company_urlpatterns: list = []  # mounted at /api/v1/c/<slug:company>/
global_urlpatterns: list = [
    path("auth/login", views.LoginView.as_view(), name="accounts:auth-login"),
    path("auth/refresh", views.RefreshView.as_view(), name="accounts:auth-refresh"),
    path("auth/logout", views.LogoutView.as_view(), name="accounts:auth-logout"),
    path(
        "auth/password/change", views.PasswordChangeView.as_view(), name="accounts:password-change"
    ),
    path(
        "auth/password/forgot", views.ForgotPasswordView.as_view(), name="accounts:password-forgot"
    ),
    path("auth/password/reset", views.ResetPasswordView.as_view(), name="accounts:password-reset"),
    path("me", views.MeView.as_view(), name="accounts:me"),
]  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
