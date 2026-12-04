"""The interview list: scoping, filters, the flagged row (U21 C5 server side)."""

from __future__ import annotations

import datetime as dt

import pytest
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.interviews.factories import InterviewBatchFactory, InterviewFactory
from apps.interviews.models import Interview
from apps.interviews.tests.conftest import BASE
from apps.jobs.factories import JobPostFactory
from core.formatting import to_ist
from core.testing.asserts import assert_other_company_denied, assert_permission_matrix

pytestmark = pytest.mark.django_db

URL = f"{BASE}/interviews"


def ids(resp) -> set[str]:
    assert resp.status_code == 200, resp.content
    return {row["id"] for row in resp.json()["results"]}


@pytest.fixture
def rows(w):
    """``d1``: department-1 job ``w.j1``. ``own``: ``w.job`` (department 1, panel = panel_user and
    other_panelist). ``jp``: the world's department-2 panel job."""
    out = type("Rows", (), {})()
    out.d1 = InterviewFactory(application=ApplicationFactory(job_post=w.j1, stage="interview"))
    out.jp = Interview.objects.get(application=w.ap_live)  # department 2, panel job
    out.own = InterviewFactory(application=ApplicationFactory(job_post=w.job, stage="interview"))
    return out


def test_hr_admin_and_recruiter_see_the_company(w, api, rows):
    for user in (w.hr, w.rec):
        got = ids(api(user).get(URL))
        assert {str(rows.d1.pk), str(rows.own.pk)} <= got


def test_hiring_manager_sees_only_their_jobs(w, api, rows):
    got = ids(api(w.hm).get(URL))
    assert {str(rows.d1.pk), str(rows.own.pk)} <= got  # both on department-1 jobs
    assert str(rows.jp.pk) not in got  # department 2, not named


def test_panel_member_sees_only_the_jobs_they_sit_on(w, api, rows):
    got = ids(api(w.panel_user).get(URL))
    assert str(rows.own.pk) in got
    assert str(rows.d1.pk) not in got
    assert str(rows.jp.pk) in got
    for row in api(w.panel_user).get(URL).json()["results"]:
        assert row["jobId"] in {str(w.jp.pk), str(w.job.pk)}


def test_list_permissions(w, api, outsider):
    assert_permission_matrix(
        URL, "get", allowed=[w.hr, w.rec, w.hm, w.panel_user], denied=[w.nobody]
    )
    assert_other_company_denied(api(outsider), "get", URL)


def test_another_companys_interviews_never_appear(w, api, other_company, rows):
    foreign = InterviewFactory(
        application=ApplicationFactory(
            job_post=JobPostFactory(company=other_company, state="published"), stage="interview"
        )
    )
    assert str(foreign.pk) not in ids(api(w.hr).get(URL))


def test_row_shape_and_flag(w, api, rows):
    rows.own.candidate_response = "declined"
    rows.own.response_reason = "Family event"
    rows.own.response_source = "candidate"
    rows.own.responded_at = timezone.now()
    rows.own.save()
    resp = api(w.hr).get(URL, {"response": "declined"})
    [row] = resp.json()["results"]
    assert row["id"] == str(rows.own.pk)
    assert row["flagged"] is True and row["response"] == "declined"
    assert row["responseReason"] == "Family event" and row["responseSource"] == "candidate"
    assert {"number", "candidateName", "jobTitle", "roundName", "startsAt", "state"} <= set(row)
    assert "panel" not in str(row).lower()
    # A cancelled interview is no longer flagged even though the answer stays declined.
    rows.own.state = "cancelled"
    rows.own.save()
    [row] = api(w.hr).get(URL, {"response": "declined"}).json()["results"]
    assert row["flagged"] is False


def test_filters(w, api, rows):
    client = api(w.hr)
    rows.d1.mode, rows.d1.venue, rows.d1.meeting_url = "virtual", "", "https://meet.example.test/x"
    rows.d1.save()
    rows.own.state = "postponed"
    rows.own.save()
    assert str(rows.d1.pk) in ids(client.get(URL, {"mode": "virtual"}))
    assert str(rows.own.pk) not in ids(client.get(URL, {"mode": "virtual"}))
    assert ids(client.get(URL, {"state": "postponed"})) == {str(rows.own.pk)}
    assert ids(client.get(URL, {"jobId": str(w.j1.pk)})) == {str(rows.d1.pk)}
    assert ids(client.get(URL, {"applicationId": str(rows.d1.application_id)})) == {str(rows.d1.pk)}
    batch = InterviewBatchFactory(job_post=w.j1)
    rows.d1.batch = batch
    rows.d1.save()
    assert ids(client.get(URL, {"batchId": str(batch.pk)})) == {str(rows.d1.pk)}


def test_date_range_search_and_sort(w, api, rows):
    client = api(w.hr)
    rows.d1.starts_at = timezone.now() + dt.timedelta(days=20)
    rows.d1.save()
    day = to_ist(rows.d1.starts_at).date().isoformat()
    assert ids(client.get(URL, {"startsAt_from": day, "startsAt_to": day})) == {str(rows.d1.pk)}
    name = rows.own.application.candidate.full_name
    assert str(rows.own.pk) in ids(client.get(URL, {"search": name}))
    ordered = [r["id"] for r in client.get(URL, {"sort": "-startsAt"}).json()["results"]]
    assert ordered[0] == str(rows.d1.pk)


def test_a_bad_filter_value_is_a_400(w, api):
    assert api(w.hr).get(URL, {"state": "nonsense"}).status_code == 400
