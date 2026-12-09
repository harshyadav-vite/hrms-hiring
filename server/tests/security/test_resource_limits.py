"""C3 unrestricted resource consumption (U31). Row: API-4 (OWASP API4:2023).

Request body caps (12 MB; 512 KB on the public apply), page size cap (250), per-IP rate limits on the
public endpoints (120 per minute) and exports (20 per minute), bulk actions above 500 rows answered 202
(background), and selections above 5,000 refused. Rate-limit tests run inside one fixed one-minute
window, with the clock frozen in the past and the clients created inside the frozen block.
"""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest
import time_machine

pytestmark = pytest.mark.django_db

IST = ZoneInfo("Asia/Kolkata")
WINDOW = dt.datetime(2026, 12, 3, 10, 0, 30, tzinfo=IST)  # a fixed past minute, inside one window


def _frozen():
    return time_machine.travel(WINDOW, tick=False)


@pytest.mark.xfail(
    strict=True,
    reason="BUG-U31-02: a body over the 12 MB cap raises RequestDataTooBig, answered 500 instead of 413",
)
def test_api4_a_request_body_over_twelve_megabytes_is_refused(api, hr_admin, company):
    from apps.requisitions.models import Requisition

    before = Requisition.objects.count()
    big = b'{"roleTitle": "' + b"x" * (13 * 1024 * 1024) + b'"}'
    resp = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/requisitions",
        big,
        content_type="application/json",
    )
    assert resp.status_code in (400, 413), resp.status_code
    assert Requisition.objects.count() == before


def test_api4_page_size_is_capped_at_250(api, hr_admin, company):
    resp = api(hr_admin).get(f"/api/v1/c/{company.slug}/applications", {"pageSize": 1000})
    if resp.status_code == 200:
        body = resp.json()
        rows = body["results"] if isinstance(body, dict) and "results" in body else body
        assert len(rows) <= 250
    else:
        assert resp.status_code == 400, resp.status_code


def test_api4_public_endpoints_are_limited_to_120_a_minute_per_ip(anon_api, company):
    """The 121st public call inside one minute answers 429; every earlier call is served."""
    url = f"/api/v1/public/companies/{company.slug}"
    with _frozen():
        statuses = [anon_api.get(url).status_code for _ in range(121)]
    assert all(s == 200 for s in statuses[:120]), statuses[:5]
    assert statuses[-1] == 429, statuses[-3:]


def test_api4_exports_are_limited_to_twenty_a_minute(api, hr_admin, company):
    with _frozen():
        client = api(hr_admin)
        statuses = [
            client.get(f"/api/v1/c/{company.slug}/applications/export", {"format": "csv"}).status_code
            for _ in range(21)
        ]
    assert statuses[-1] == 429, statuses[-3:]
    assert all(s == 200 for s in statuses[:20]), statuses[:20]


def test_api4_bulk_over_500_rows_is_queued_for_background_work(monkeypatch):
    """Above 500 actionable rows ``run_bulk`` hands the work to Celery (202 at the HTTP layer).
    A selection of unknown ids is answered per row (NOT_FOUND) in the request, so the threshold is
    checked on the bulk core with the enqueue step replaced."""
    from core import bulk

    queued: list[int] = []

    def fake_enqueue(items, *_a, **_k):
        queued.append(len(items))
        return {"queued": True}

    monkeypatch.setattr(bulk, "_enqueue", fake_enqueue)
    assert bulk.ASYNC_THRESHOLD == 500
    result = bulk.run_bulk(list(range(501)), lambda *_a: None, None, "u31.probe")
    assert result == {"queued": True}
    assert queued == [501]


def test_api4_a_selection_over_five_thousand_is_refused(api, hr_admin, company):
    ids = [str(uuid.uuid4()) for _ in range(5001)]
    resp = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/jobs/bulk/close",
        {"ids": ids, "selectAll": False},
        format="json",
    )
    assert resp.status_code in (400, 413, 422), resp.status_code


def test_api4_public_apply_body_is_capped_at_512_kilobytes(anon_api, company):
    """The apply endpoint refuses a body above its cap before parsing it (apply_views)."""
    from apps.candidates import apply_views

    assert apply_views.APPLY_BODY_LIMIT == 512 * 1024
    job_url = f"/api/v1/public/jobs/{uuid.uuid4()}/apply"
    resp = anon_api.post(job_url, b"{" + b"a" * (600 * 1024) + b"}", content_type="application/json")
    assert resp.status_code in (400, 404, 413), resp.status_code


def test_api4_upload_and_import_caps():
    """Uploads: 5 MB default; imports: 5,000 rows, 5 MB file (core.importer constants)."""
    from core import importer

    assert importer.MAX_FILE_BYTES == 5 * 1024 * 1024
    assert importer.MAX_ROWS == 5000
