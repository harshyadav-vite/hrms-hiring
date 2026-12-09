"""Regression for BUG-U31-02: a 13 MB body on a real endpoint is 413, not 500."""

import pytest

pytestmark = pytest.mark.django_db


def test_u31_02_oversize_body_is_413_not_500(api, hr_admin, company, caplog):
    from apps.requisitions.models import Requisition

    big = b'{"roleTitle": "' + b"x" * (13 * 1024 * 1024) + b'"}'
    resp = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/requisitions", big, content_type="application/json"
    )
    assert resp.status_code == 413
    assert resp["Content-Type"].startswith("application/problem+json")
    assert resp.json()["code"] == "PAYLOAD_TOO_LARGE"
    assert not Requisition.objects.exists()
    assert not [r for r in caplog.records if r.levelname == "ERROR"]
