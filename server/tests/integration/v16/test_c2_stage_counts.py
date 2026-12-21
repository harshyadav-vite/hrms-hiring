"""Stage counts stay right after bulk moves and scheduling (U58, v1.6 item 6; SEC-V16-02).

The job page's counts must equal what the applicants grid shows for each stage, and the totals must
add up, after every change of stage.
"""

from __future__ import annotations

import datetime as dt

import pytest
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Application
from apps.jobs.factories import JobPostFactory
from tests.integration.v16.helpers import ok

pytestmark = pytest.mark.django_db


def _counts(api, user, company, job):
    return ok(api(user).get(f"/api/v1/c/{company.slug}/applications/stage-counts/{job.pk}"))


def _grid_count(api, user, company, job, stage: str) -> int:
    body = ok(
        api(user).get(
            f"/api/v1/c/{company.slug}/applications",
            {"job": str(job.pk), "stage": stage},
        )
    )
    rows = body["results"] if isinstance(body, dict) else body
    return len(rows)


def _check(api, user, company, job) -> dict:
    body = _counts(api, user, company, job)
    by_key = {s["key"]: s["count"] for s in body["stages"]}
    closed = {s["key"]: s["count"] for s in body["closed"]}
    assert body["total"] == sum(by_key.values()) + sum(closed.values())
    assert body["open"] == sum(c for k, c in by_key.items() if k != "hired")
    for key, count in {**by_key, **closed}.items():
        assert count == _grid_count(api, user, company, job, key), f"stage {key}"
    return body


def test_counts_match_the_grid_after_bulk_moves_and_a_schedule(company, hr_admin, api):
    job = JobPostFactory(company=company, state="published", visibility="public")
    apps = [ApplicationFactory(job_post=job, company=company, stage="applied") for _ in range(4)]
    first = _check(api, hr_admin, company, job)
    assert {s["key"]: s["count"] for s in first["stages"]}["applied"] == 4

    ids = [str(a.pk) for a in apps[:2]]
    moved = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/applications/bulk/move",
        {"ids": ids, "toStage": "shortlisted"},
        format="json",
    )
    assert moved.status_code == 200, moved.content
    after_move = _check(api, hr_admin, company, job)
    by_key = {s["key"]: s["count"] for s in after_move["stages"]}
    assert by_key["applied"] == 2 and by_key["shortlisted"] == 2

    scheduled = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/applications/{apps[0].pk}/interviews",
        {
            "roundNo": 1,
            "startsAt": (timezone.now() + dt.timedelta(days=3)).isoformat(),
            "durationMinutes": 30,
            "mode": "virtual",
            "meetingUrl": "https://meet.example.test/round-1",
        },
        format="json",
    )
    assert scheduled.status_code in (200, 201), scheduled.content
    after_schedule = _check(api, hr_admin, company, job)
    assert after_schedule["total"] == 4, "scheduling never adds or removes an applicant"
    assert after_schedule["open"] == 4
    assert Application.objects.filter(job_post=job, is_open=True).count() == 4
