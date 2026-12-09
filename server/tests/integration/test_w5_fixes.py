"""Regression for BUG-U31-03: a write whose response step fails leaves no row."""

import pytest

from tests.integration.w2.helpers import requisition_body

pytestmark = pytest.mark.django_db


def test_u31_03_requisition_post_that_fails_after_the_write_leaves_no_row(
    api, hr_admin, company, department, monkeypatch
):
    from apps.requisitions import selectors
    from apps.requisitions.models import Requisition

    def boom(*_a, **_k):
        raise RuntimeError("response step failed")

    monkeypatch.setattr(selectors, "payload_for_id", boom)
    client = api(hr_admin)
    client.raise_request_exception = False
    resp = client.post(
        f"/api/v1/c/{company.slug}/requisitions",
        requisition_body(department, roleTitle="Partial Write Probe"),
        format="json",
    )
    assert resp.status_code == 500
    assert not Requisition.objects.filter(company=company).exists()
