from django.urls import path

from apps.accounts import user_views, views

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
    path("users", user_views.UserListView.as_view(), name="accounts:users"),
    path("users/export", user_views.UserExportView.as_view(), name="accounts:users-export"),
    path(
        "users/bulk/deactivate",
        user_views.BulkDeactivateView.as_view(),
        name="accounts:users-bulk-deactivate",
    ),
    path("users/<uuid:id>", user_views.UserDetailView.as_view(), name="accounts:user"),
    path(
        "users/<uuid:id>/companies",
        user_views.UserCompaniesView.as_view(),
        name="accounts:user-companies",
    ),
    path(
        "users/<uuid:id>/deactivate",
        user_views.UserDeactivateView.as_view(),
        name="accounts:user-deactivate",
    ),
    path(
        "users/<uuid:id>/reactivate",
        user_views.UserReactivateView.as_view(),
        name="accounts:user-reactivate",
    ),
    path(
        "users/<uuid:id>/reset-password",
        user_views.UserResetPasswordView.as_view(),
        name="accounts:user-reset-password",
    ),
]  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
