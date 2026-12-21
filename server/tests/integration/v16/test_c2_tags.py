"""Applicant tags with live applications over HTTP (U58, v1.6 item 9c; SEC-V16-02/03).

A merge moves the links of the merged tag onto the target and keeps the applications open; a
switched-off tag keeps its links (greyed) but cannot be added again; the stage counts do not move.
"""

from __future__ import annotations

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Application, ApplicationTag, Tag
from apps.jobs.factories import JobPostFactory
from tests.integration.v16.helpers import ok

pytestmark = pytest.mark.django_db


def _rows(resp):
    body = ok(resp)
    return body["results"] if isinstance(body, dict) and "results" in body else body


def _tag(api, user, app, name):
    return api(user).post(
        f"/api/v1/c/{app.company.slug}/applications/{app.pk}/tags", {"name": name}, format="json"
    )


def _tag_id(api, user, company, name):
    rows = _rows(api(user).get(f"/api/v1/c/{company.slug}/tags/admin"))
    return next(r["id"] for r in rows if r["name"].lower() == name.lower())


def _counts(api, user, company, job):
    return ok(api(user).get(f"/api/v1/c/{company.slug}/applications/stage-counts/{job.pk}"))


def test_merge_and_deactivate_while_applications_are_live(company, hr_admin, api):
    job = JobPostFactory(company=company, state="published", visibility="public")
    a = ApplicationFactory(job_post=job, company=company, stage="shortlisted")
    b = ApplicationFactory(job_post=job, company=company, stage="interview")
    assert _tag(api, hr_admin, a, "Ready soon").status_code in (200, 201)
    assert _tag(api, hr_admin, b, "ready SOON").status_code in (200, 201)  # the same tag, any case
    assert _tag(api, hr_admin, b, "Top pick").status_code in (200, 201)
    before = _counts(api, hr_admin, company, job)
    assert before["open"] == 2

    ready = _tag_id(api, hr_admin, company, "Ready soon")
    top = _tag_id(api, hr_admin, company, "Top pick")
    merged = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/tags/{ready}/merge", {"targetId": top}, format="json"
    )
    assert merged.status_code == 200, merged.content
    assert Tag.objects.get(pk=ready).status == "inactive"
    assert str(Tag.objects.get(pk=ready).merged_into_id) == top
    assert ApplicationTag.objects.filter(application=a, tag_id=top).exists()
    assert not ApplicationTag.objects.filter(tag_id=ready).exists(), "the links moved to the target"
    again = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/tags/{ready}/merge", {"targetId": top}, format="json"
    )
    assert again.status_code in (400, 409), "a merged tag cannot be merged twice"
    assert _counts(api, hr_admin, company, job) == before, "a merge moves no application"

    off = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/tags/{top}/deactivate",
        {"reason": "Not used any more"},
        format="json",
    )
    assert off.status_code == 200, off.content
    # the links stay, so the applications still show the tag (greyed)
    detail = ok(api(hr_admin).get(f"/api/v1/c/{company.slug}/applications/{b.pk}"))
    shown = [t["name"] if isinstance(t, dict) else t for t in detail.get("tags", [])]
    assert "Top pick" in shown
    # a switched-off tag is refused when added again, on a live application
    resp = _tag(api, hr_admin, a, "Top pick")
    assert resp.status_code == 400
    assert _counts(api, hr_admin, company, job) == before
    assert Application.objects.get(pk=a.pk).is_open and Application.objects.get(pk=b.pk).is_open
