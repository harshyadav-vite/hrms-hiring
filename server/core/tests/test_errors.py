import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.http import Http404
from django.urls import path
from rest_framework import serializers
from rest_framework.test import APIClient
from rest_framework.views import APIView

from core import errors


class _Boom(APIView):
    authentication_classes: list = []
    permission_classes: list = []
    exc: Exception = Exception("secret internals: db password=hunter2")

    def get(self, request):
        raise self.exc


def _view(exc):
    return type("V", (_Boom,), {"exc": exc}).as_view()


class _InputSerializer(serializers.Serializer):
    full_name = serializers.CharField()
    phone_number = serializers.CharField(min_length=10)


class _ValidateView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    def post(self, request):
        _InputSerializer(data=request.data).is_valid(raise_exception=True)
        return None


urlpatterns = [
    path("t/domain", _view(errors.DomainError("Plain detail."))),
    path(
        "t/validation",
        _view(errors.ValidationFailed("Bad.", field_errors={"first_name": ["Required."]})),
    ),
    path("t/notfound", _view(errors.NotFound("No such job."))),
    path("t/forbidden", _view(errors.Forbidden("Nope."))),
    path("t/conflict", _view(errors.Conflict("Clash."))),
    path("t/stale", _view(errors.StaleWrite("Changed."))),
    path("t/state", _view(errors.StateNotAllowed("Wrong state."))),
    path("t/rate", _view(errors.RateLimited("Slow down.", retry_after=30))),
    path("t/unauth", _view(errors.Unauthenticated("Sign in."))),
    path("t/custom-code", _view(errors.Unauthenticated("Expired.", code="TOKEN_EXPIRED"))),
    path("t/http404", _view(Http404())),
    path("t/denied", _view(PermissionDenied())),
    path("t/integrity", _view(IntegrityError("duplicate key value violates unique constraint x"))),
    path("t/crash", _view(RuntimeError("secret internals: db password=hunter2"))),
    path("t/serializer", _ValidateView.as_view()),
]

pytestmark = pytest.mark.urls(__name__)


@pytest.mark.parametrize(
    ("url", "status", "code"),
    [
        ("/t/domain", 400, "DOMAIN_ERROR"),
        ("/t/validation", 400, "VALIDATION_ERROR"),
        ("/t/notfound", 404, "NOT_FOUND"),
        ("/t/forbidden", 403, "FORBIDDEN"),
        ("/t/conflict", 409, "CONFLICT"),
        ("/t/stale", 409, "STALE_WRITE"),
        ("/t/state", 409, "STATE_NOT_ALLOWED"),
        ("/t/rate", 429, "RATE_LIMITED"),
        ("/t/unauth", 401, "NOT_AUTHENTICATED"),
        ("/t/custom-code", 401, "TOKEN_EXPIRED"),
        ("/t/http404", 404, "NOT_FOUND"),
        ("/t/denied", 403, "FORBIDDEN"),
        ("/t/integrity", 409, "CONFLICT"),
        ("/t/crash", 500, "INTERNAL_ERROR"),
    ],
)
def test_each_error_has_problem_shape(url, status, code):
    resp = APIClient().get(url)
    assert resp.status_code == status
    assert resp["Content-Type"].startswith("application/problem+json")
    body = resp.json()
    assert body["code"] == code
    assert body["title"] and body["detail"]
    assert body["traceId"] == resp["X-Request-Id"]


def test_domain_error_detail_is_passed_through():
    assert APIClient().get("/t/notfound").json()["detail"] == "No such job."


def test_field_errors_are_camel_cased():
    body = APIClient().get("/t/validation").json()
    assert body["fieldErrors"] == {"firstName": ["Required."]}


def test_serializer_validation_error_is_camel_cased():
    resp = APIClient().post("/t/serializer", {"phone_number": "123"}, format="json")
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert set(body["fieldErrors"]) == {"fullName", "phoneNumber"}
    assert all(isinstance(v, list) and v for v in body["fieldErrors"].values())


def test_rate_limited_sets_retry_after():
    assert APIClient().get("/t/rate")["Retry-After"] == "30"


def test_unauthenticated_sets_www_authenticate():
    assert APIClient().get("/t/unauth")["WWW-Authenticate"] == "Bearer"


def test_500_hides_internals():
    resp = APIClient().get("/t/crash")
    text = resp.content.decode()
    assert "hunter2" not in text and "secret internals" not in text and "RuntimeError" not in text
    assert "Traceback" not in text


def test_integrity_error_text_is_generic():
    text = APIClient().get("/t/integrity").content.decode()
    assert "duplicate key" not in text and "constraint" not in text


def test_incoming_request_id_is_echoed():
    resp = APIClient().get("/t/notfound", HTTP_X_REQUEST_ID="abcdef0123456789")
    assert resp["X-Request-Id"] == "abcdef0123456789"
    assert resp.json()["traceId"] == "abcdef0123456789"


def test_bad_incoming_request_id_is_replaced():
    resp = APIClient().get("/t/notfound", HTTP_X_REQUEST_ID="bad id with spaces\tand tab")
    assert resp["X-Request-Id"] != "bad id with spaces\tand tab"
    assert len(resp["X-Request-Id"]) == 32


def test_business_rejection_logs_at_info_not_error():
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        APIClient().get("/t/stale")
    records = [r for r in logs if r["event"] == "request.domain_error"]
    assert records and records[0]["log_level"] == "info"
    assert not [r for r in logs if r["log_level"] == "error"]


def test_unknown_url_is_problem_json_404():
    from django.test import override_settings

    with override_settings(ROOT_URLCONF="config.urls"):
        resp = APIClient().get("/api/v1/nothing-here")
    assert resp.status_code == 404
    assert resp["Content-Type"].startswith("application/problem+json")
    assert resp.json()["code"] == "NOT_FOUND"
