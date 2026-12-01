from django.urls import path

from apps.candidates import public_views

company_urlpatterns: list = []  # mounted at /api/v1/c/<slug:company>/
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = [
    path("otp/send", public_views.OtpSendView.as_view(), name="candidates:otp-send"),
    path("otp/verify", public_views.OtpVerifyView.as_view(), name="candidates:otp-verify"),
]  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
