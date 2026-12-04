from django.urls import path

from apps.search import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("search", views.SearchView.as_view(), name="search:search"),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
