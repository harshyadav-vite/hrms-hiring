from django.urls import path

from apps.jobs import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("jobs", views.JobListCreateView.as_view(), name="jobs:job-list"),
    path("jobs/export", views.JobsExport.as_view(), name="jobs:job-export"),
    path(
        "jobs/eligible-requisitions",
        views.EligibleRequisitionsView.as_view(),
        name="jobs:eligible-requisitions",
    ),
    path("jobs/people", views.PeopleView.as_view(), name="jobs:people"),
    path("jobs/<uuid:id>", views.JobDetailView.as_view(), name="jobs:job-detail"),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
