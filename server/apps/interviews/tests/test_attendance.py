"""Attendance on interview day and the day list (U25 C1)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.interviews.factories import InterviewBatchFactory, InterviewFactory
from apps.interviews.models import Interview
from apps.interviews.tests.conftest import BASE, soon
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def iv(w):
    application = ApplicationFactory(job_post=w.job, stage="interview")
    return InterviewFactory(application=application, starts_at=soon(5))


def mark(client, interview, value, **extra):
    return client.post(
        f"{BASE}/interviews/{interview.pk}/attendance",
        {"attendance": value},
        format="json",
        **extra,
    )


def events(kind: str):
    return Event.objects.filter(event_type=kind)


# --- attendance ---------------------------------------------------------------------------


def test_recruiter_marks_present_and_nothing_else_moves(w, api, iv):
    resp = mark(api(w.rec), iv, "present")
    assert resp.status_code == 200, resp.content
    assert resp.json()["attendance"] == "present"
    iv.refresh_from_db()
    assert iv.attendance == "present" and iv.state == "scheduled"
    iv.application.refresh_from_db()
    assert iv.application.stage == "interview"  # H07: no stage move
    [event] = events("interviews.interview.attendance_set")
    assert event.payload["before"] == {"attendance": None}
    assert event.payload["after"] == {"attendance": "present"}
    assert event.payload["application_id"] == str(iv.application_id)


def test_absent_is_a_no_show_and_the_application_stays_in_interview(w, api, iv):
    assert mark(api(w.hm), iv, "absent").status_code == 200
    iv.refresh_from_db()
    assert iv.attendance == "absent"
    iv.application.refresh_from_db()
    assert iv.application.stage == "interview" and iv.application.is_open


def test_same_value_twice_is_409_and_one_event(w, api, iv):
    client = api(w.rec)
    assert mark(client, iv, "present").status_code == 200
    assert_problem(mark(client, iv, "present"), 409, "CONFLICT")
    assert_event("interviews.interview.attendance_set", subject=iv, count=1)


def test_the_same_idempotency_key_replays_the_answer(w, api, iv):
    client = api(w.rec)
    first = mark(client, iv, "present", HTTP_IDEMPOTENCY_KEY="u25-attendance-key")
    again = mark(client, iv, "present", HTTP_IDEMPOTENCY_KEY="u25-attendance-key")
    assert first.status_code == again.status_code == 200
    assert again["Idempotent-Replay"] == "true"
    assert_event("interviews.interview.attendance_set", subject=iv, count=1)


def test_changing_the_value_writes_a_second_event_with_before_and_after(w, api, iv):
    client = api(w.hr)
    assert mark(client, iv, "present").status_code == 200
    assert mark(client, iv, "absent").status_code == 200
    first, second = events("interviews.interview.attendance_set").order_by("occurred_at")
    assert second.payload["before"] == {"attendance": "present"}
    assert second.payload["after"] == {"attendance": "absent"}
    assert first.payload["after"] == {"attendance": "present"}


@pytest.mark.parametrize("state", ["cancelled", "postponed", "completed"])
def test_only_scheduled_interviews_take_attendance(w, api, iv, state):
    Interview.objects.filter(pk=iv.pk).update(state=state)
    assert_problem(mark(api(w.rec), iv, "present"), 409, "STATE_NOT_ALLOWED")
    assert not events("interviews.interview.attendance_set").exists()


def test_a_closed_application_takes_no_attendance(w, api):
    closed = InterviewFactory(
        application=ApplicationFactory(job_post=w.job, stage="withdrawn"), starts_at=soon(5)
    )
    assert not closed.application.is_open
    assert_problem(mark(api(w.rec), closed, "present"), 409, "STATE_NOT_ALLOWED")


def test_an_unknown_value_is_a_validation_error(w, api, iv):
    resp = mark(api(w.rec), iv, "late")
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_attendance_permissions(w, iv, api, outsider):
    url = f"{BASE}/interviews/{iv.pk}/attendance"
    assert_permission_matrix(
        url,
        "post",
        allowed=[w.hr, w.rec, w.hm],
        denied=[w.panel_user, w.other_panelist, w.nobody],
        data_factory=lambda user: {"attendance": "present"},
    )
    assert_other_company_denied(api(outsider), "post", url, {"attendance": "present"})


def test_a_panel_member_without_the_role_cannot_mark_even_on_their_own_job(w, api, iv):
    resp = mark(api(w.panel_user), iv, "present")
    assert_problem(resp, 403, "FORBIDDEN")
    iv.refresh_from_db()
    assert iv.attendance is None


def test_another_companys_interview_is_404(w, api, other_company):
    from apps.jobs.factories import JobPostFactory

    foreign = InterviewFactory(
        application=ApplicationFactory(
            job_post=JobPostFactory(company=other_company, state="published"), stage="interview"
        )
    )
    assert_problem(mark(api(w.hr), foreign, "present"), 404, "NOT_FOUND")


def test_a_hiring_manager_outside_the_department_gets_404(w, api):
    other_job_interview = InterviewFactory(
        application=ApplicationFactory(job_post=w.j2, stage="interview"), starts_at=soon(5)
    )
    assert_problem(mark(api(w.hm), other_job_interview, "present"), 404, "NOT_FOUND")


# --- the day list -------------------------------------------------------------------------


@pytest.fixture
def day(w):
    batch = InterviewBatchFactory(job_post=w.job, round_no=1, date=soon(5).date())
    base = soon(5, hour=10)
    rows = []
    for i, name in enumerate(["Meera Rao", "Arun Das", "Kavya Nair"]):
        app = ApplicationFactory(job_post=w.job, stage="interview", candidate__full_name=name)
        rows.append(
            InterviewFactory(
                application=app,
                batch=batch,
                starts_at=base + dt.timedelta(minutes=30 * (2 - i)),  # inserted out of order
                candidate_response="confirmed" if i == 0 else "awaiting",
                responded_at=timezone.now() if i == 0 else None,
                response_source="candidate" if i == 0 else None,
            )
        )
    cancelled = InterviewFactory(
        application=ApplicationFactory(job_post=w.job, stage="shortlisted"),
        batch=batch,
        state="cancelled",
        starts_at=base,
    )
    return batch, rows, cancelled


def test_day_list_is_in_slot_order_with_response_and_attendance(w, api, day):
    batch, rows, cancelled = day
    Interview.objects.filter(pk=rows[0].pk).update(attendance="present")
    resp = api(w.rec).get(f"{BASE}/interview-batches/{batch.pk}")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    names = [s["candidateName"] for s in body["slots"]]
    assert names == ["Kavya Nair", "Arun Das", "Meera Rao"]  # by start time
    assert str(cancelled.pk) not in {s["interviewId"] for s in body["slots"]}
    meera = body["slots"][2]
    assert meera["response"] == "confirmed" and meera["attendance"] == "present"
    assert meera["number"] and meera["applicationId"] == str(rows[0].application_id)
    assert body["counts"] == {"total": 3, "present": 1, "absent": 0, "unmarked": 2}
    assert body["roundName"] == "Technical" and body["date"] == batch.date.isoformat()
    assert body["can"]["attendance"] is True


def test_day_list_carries_no_contact_details(w, api, day):
    batch, rows, _ = day
    text = api(w.hr).get(f"{BASE}/interview-batches/{batch.pk}").content.decode()
    email = rows[0].application.candidate.email
    assert email not in text and "phone" not in text.lower()


def test_a_panel_member_sees_the_day_but_cannot_mark(w, api, day):
    batch, _, _ = day
    body = api(w.panel_user).get(f"{BASE}/interview-batches/{batch.pk}").json()
    assert len(body["slots"]) == 3 and body["can"]["attendance"] is False


def test_day_list_permissions(w, api, day, outsider):
    batch, _, _ = day
    url = f"{BASE}/interview-batches/{batch.pk}"
    assert_permission_matrix(
        url, "get", allowed=[w.hr, w.rec, w.hm, w.panel_user], denied=[w.nobody]
    )
    assert_other_company_denied(api(outsider), "get", url)


def test_a_hiring_manager_outside_the_department_gets_404_for_the_day(w, api):
    batch = InterviewBatchFactory(job_post=w.j2, round_no=1)
    assert_problem(api(w.hm).get(f"{BASE}/interview-batches/{batch.pk}"), 404, "NOT_FOUND")


def test_a_panel_member_of_another_job_gets_404_for_the_day(w, api):
    batch = InterviewBatchFactory(job_post=w.j2, round_no=1)
    assert_problem(api(w.panel_user).get(f"{BASE}/interview-batches/{batch.pk}"), 404, "NOT_FOUND")


# --- U64: attendance and the written test stay independent --------------------------------


def test_marking_absent_or_present_never_writes_a_test_result(w, api, iv):
    from apps.assessments.factories import AssessmentFactory
    from apps.assessments.models import AssessmentResult

    AssessmentFactory(job_post=w.job)
    client = api(w.hm)
    assert mark(client, iv, "absent").status_code == 200
    assert mark(client, iv, "present").status_code == 200
    assert not AssessmentResult.objects.filter(application=iv.application).exists()
    assert not Event.objects.filter(event_type__startswith="assessments.result").exists()


def test_absent_with_marks_already_entered_is_allowed_and_keeps_the_marks(w, api, iv):
    from apps.assessments.factories import AssessmentResultFactory

    result = AssessmentResultFactory(
        application=iv.application, assessment__job_post=w.job, marks=Decimal("30.0")
    )
    assert mark(api(w.hm), iv, "absent").status_code == 200
    result.refresh_from_db()
    assert result.marks == Decimal("30.0") and result.attended is True


def test_day_list_shows_the_test_state_only_to_someone_who_may_score(w, api, day):
    from apps.assessments.factories import AssessmentFactory, AssessmentResultFactory

    batch, rows, _ = day
    assessment = AssessmentFactory(job_post=w.job)
    AssessmentResultFactory(
        application=rows[0].application, assessment=assessment, marks=Decimal("12.0")
    )
    AssessmentResultFactory(
        application=rows[1].application, assessment=assessment, attended=False, marks=None
    )
    by_name = {
        s["candidateName"]: s["test"]
        for s in api(w.hm).get(f"{BASE}/interview-batches/{batch.pk}").json()["slots"]
    }
    assert by_name == {"Meera Rao": "marks", "Arun Das": "did_not_take", "Kavya Nair": None}
    for user in (w.rec, w.panel_user):
        slots = api(user).get(f"{BASE}/interview-batches/{batch.pk}").json()["slots"]
        assert {s["test"] for s in slots} == {None}
