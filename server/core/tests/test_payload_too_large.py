"""Oversize request bodies answer 413 PAYLOAD_TOO_LARGE, logged as a warning (BUG-U31-02)."""

import pytest
from django.urls import path
from rest_framework.response import Response

from core.testing.asserts import assert_problem
from core.tests.models import Widget
from core.views import CompanyAPIView


class Echo(CompanyAPIView):
    def post(self, request, company):
        return Response({"keys": sorted(request.data)}, 201)


urlpatterns = [path("api/v1/c/<slug:company>/echo", Echo.as_view())]
pytestmark = [pytest.mark.urls(__name__), pytest.mark.django_db]


def test_an_oversize_body_is_413_payload_too_large_logged_as_a_warning(
    api, hr_admin, company, settings
):
    from structlog.testing import capture_logs

    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 1024
    client = api(hr_admin)
    client.raise_request_exception = False
    with capture_logs() as logs:
        resp = client.post(
            f"/api/v1/c/{company.slug}/echo",
            b'{"x": "' + b"a" * 5000 + b'"}',
            content_type="application/json",
        )
    assert_problem(resp, 413, "PAYLOAD_TOO_LARGE")
    assert not [r for r in logs if r["log_level"] == "error"]
    assert [r for r in logs if r["event"] == "request.payload_too_large"]
    assert Widget.objects.count() == 0
