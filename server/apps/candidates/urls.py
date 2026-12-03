from django.urls import path

from apps.candidates import apply_views, public_views

company_urlpatterns: list = []  # mounted at /api/v1/c/<slug:company>/
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = [
    path("otp/send", public_views.OtpSendView.as_view(), name="candidates:otp-send"),
    path("otp/verify", public_views.OtpVerifyView.as_view(), name="candidates:otp-verify"),
    path(
        "companies/<slug:company>",
        public_views.PublicCompanyView.as_view(),
        name="candidates:public-company",
    ),
    path(
        "companies/<slug:company>/jobs",
        public_views.PublicJobListView.as_view(),
        name="candidates:public-jobs",
    ),
    path(
        "companies/<slug:company>/jobs/<slug:slug>",
        public_views.PublicJobDetailView.as_view(),
        name="candidates:public-job",
    ),
    path(
        "jobs/<uuid:job_id>/uploads",
        apply_views.UploadView.as_view(),
        name="candidates:apply-upload",
    ),
    path(
        "jobs/<uuid:job_id>/apply",
        apply_views.ApplyView.as_view(),
        name="candidates:apply-submit",
    ),
]  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
