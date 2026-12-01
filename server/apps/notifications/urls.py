from django.urls import path

from apps.notifications import views

company_urlpatterns: list = []  # mounted at /api/v1/c/<slug:company>/
global_urlpatterns: list = [
    path("notifications", views.NotificationListView.as_view(), name="notifications:list"),
    path(
        "notifications/unread-count",
        views.UnreadCountView.as_view(),
        name="notifications:unread-count",
    ),
    path("notifications/read-all", views.MarkAllReadView.as_view(), name="notifications:read-all"),
    path(
        "notifications/preferences",
        views.PreferencesView.as_view(),
        name="notifications:preferences",
    ),
    path("notifications/<uuid:id>/read", views.MarkReadView.as_view(), name="notifications:read"),
]  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
