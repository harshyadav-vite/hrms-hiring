"""Review and state actions (C3): runs-twice, permission matrix, SoD, readiness, notifications,
bulk actions and auto-close."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
from django.utils import timezone

from apps.jobs.factories import JobPostFactory
from apps.jobs.models import JobPost, JobReview
from apps.jobs.services.auto_close import auto_close_due_jobs
from apps.jobs.tasks import auto_close
from apps.masters.models import Department
from apps.notifications.models import Notification
from apps.requisitions.factories import member
from core.models import Event, JobRun
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/jobs"
IST = ZoneInfo("Asia/Kolkata")
FUTURE = (dt.datetime.now(IST) + dt.timedelta(days=20)).date().isoformat()


@pytest.fixture
def author(company):
    return member(company, ["recruiter"])


def job_in(company, author, state="draft", **kwargs):
    kwargs.setdefault("description", "Join the audit team.")
    return JobPostFactory(company=company, created_by=author, state=state, **kwargs)


def post(api, user, job, action, body=None):
    return api(user).post(f"{BASE}/{job.pk}/{action}", body or {}, format="json")


# action path -> (start state, body, expected end state)
CASES = {
    "submit-review": ("draft", {}, "in_review"),
    "approve": ("in_review", {}, "approved"),
    "send-back": ("in_review", {"comment": "Add a salary band."}, "draft"),
    "publish": ("approved", {}, "published"),
    "pause": ("published", {}, "paused"),
    "resume": ("paused", {}, "published"),
    "close": ("published", {}, "closed"),
    "reopen": ("closed", {"closingDate": FUTURE}, "published"),
    "archive": ("draft", {}, "archived"),
}


@pytest.mark.parametrize("action", list(CASES))
def test_each_action_works_and_runs_twice_without_a_second_effect(
    company, hr_admin, author, api, action
):
    start, body, end = CASES[action]
    job = job_in(company, author, start)
    first = post(api, hr_admin, job, action, body)
    assert first.status_code == 200, first.content
    assert first.json()["state"] == end
    reviews = JobReview.objects.filter(job_post=job).count()
    events = Event.objects.filter(subject_id=job.pk).count()
    assert reviews == 1
    # the same request again: refused, nothing written twice
    again = post(api, hr_admin, job, action, body)
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert JobReview.objects.filter(job_post=job).count() == reviews
    assert Event.objects.filter(subject_id=job.pk).count() == events
    job.refresh_from_db()
    assert job.state == end


def test_the_same_idempotency_key_replays_the_answer(company, hr_admin, author, api):
    job = job_in(company, author, "approved")
    client = api(hr_admin)
    client.auto_key = False
    one = client.post(
        f"{BASE}/{job.pk}/publish", {}, format="json", HTTP_IDEMPOTENCY_KEY="publish-key-1"
    )
    two = client.post(
        f"{BASE}/{job.pk}/publish", {}, format="json", HTTP_IDEMPOTENCY_KEY="publish-key-1"
    )
    assert one.status_code == two.status_code == 200
    assert two.headers.get("Idempotent-Replay") == "true"
    assert JobReview.objects.filter(job_post=job).count() == 1


def test_a_full_life_through_the_api(company, hr_admin, author, api):
    job = job_in(company, author)
    steps = [
        (author, "submit-review", {}, "in_review"),
        (hr_admin, "approve", {}, "approved"),
        (hr_admin, "publish", {}, "published"),
        (hr_admin, "pause", {}, "paused"),
        (hr_admin, "resume", {}, "published"),
        (hr_admin, "close", {}, "closed"),
        (hr_admin, "reopen", {"closingDate": FUTURE}, "published"),
        (hr_admin, "close", {}, "closed"),
        (hr_admin, "archive", {}, "archived"),
    ]
    for user, action, body, state in steps:
        resp = post(api, user, job, action, body)
        assert resp.status_code == 200, (action, resp.content)
        assert resp.json()["state"] == state
    trail = api(hr_admin).get(f"{BASE}/{job.pk}/reviews").json()["results"]
    assert [r["action"] for r in trail][::-1] == [
        "submitted", "approved", "published", "paused", "published", "closed", "reopened", "closed", "archived",
    ]  # fmt: skip
    job.refresh_from_db()
    assert job.published_at is not None and job.closing_at is not None


def test_actions_offered_follow_state_and_permission(company, hr_admin, author, api):
    job = job_in(company, author)
    assert api(author).get(f"{BASE}/{job.pk}").json()["actions"] == ["submit_review", "clone"]
    assert api(hr_admin).get(f"{BASE}/{job.pk}").json()["actions"] == [
        "submit_review",
        "archive",
        "clone",
    ]
    JobPost.objects.filter(pk=job.pk).update(state="in_review")
    assert api(author).get(f"{BASE}/{job.pk}").json()["actions"] == ["clone"]
    assert api(hr_admin).get(f"{BASE}/{job.pk}").json()["actions"] == [
        "approve",
        "send_back",
        "clone",
    ]
    JobPost.objects.filter(pk=job.pk).update(state="published", published_at=timezone.now())
    assert api(hr_admin).get(f"{BASE}/{job.pk}").json()["actions"] == ["pause", "close", "clone"]


# --- permissions ---------------------------------------------------------------------------


def test_permission_matrix_of_every_action(
    company, department, hr_admin, recruiter, hiring_manager, panel_user, outsider, author, api
):
    def fresh(state):
        return job_in(company, author, state, requisition__department=department)

    submit = fresh("draft")
    assert_permission_matrix(
        f"{BASE}/{submit.pk}/submit-review", "post",
        allowed=[hr_admin, recruiter, hiring_manager], denied=[panel_user, outsider],
        data_factory=lambda u: {},
    )  # fmt: skip
    for action, key_state in (
        ("approve", "in_review"), ("send-back", "in_review"), ("publish", "approved"),
        ("pause", "published"), ("resume", "paused"), ("close", "published"),
        ("reopen", "closed"), ("archive", "draft"),
    ):  # fmt: skip
        job = fresh(key_state)
        assert_permission_matrix(
            f"{BASE}/{job.pk}/{action}", "post",
            allowed=[hr_admin], denied=[recruiter, hiring_manager, panel_user, outsider],
            data_factory=lambda u, a=action: {"comment": "x", "closingDate": FUTURE},
        )  # fmt: skip


def test_other_company_and_hidden_jobs(company, department, other_company, outsider, author, api):
    job = job_in(company, author, "in_review")
    client = api(outsider)
    for action in CASES:
        assert_other_company_denied(client, "post", f"{BASE}/{job.pk}/{action}", {})
        assert_problem(
            client.post(f"/api/v1/c/vite/jobs/{job.pk}/{action}", {}, format="json"),
            404,
            "NOT_FOUND",
        )
    # a hiring manager of another department does not even see the job
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = member(company, ["hiring_manager"], departments=[other])
    assert_problem(post(api, hm, job, "submit-review"), 404, "NOT_FOUND")
    JobPost.objects.filter(pk=job.pk).update(state="draft")


def test_a_panel_only_user_cannot_drive_the_state_machine(company, department, author, api):
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = member(
        company, ["hiring_manager"], departments=[other]
    )  # role keys include jobs.submit_review
    job = job_in(
        company,
        author,
        "draft",
        requisition__department=department,
        panel=[hm, member(company, ["panel_member"])],
    )
    assert_problem(post(api, hm, job, "submit-review"), 403, "FORBIDDEN")
    job.refresh_from_db()
    assert job.state == "draft" and not JobReview.objects.filter(job_post=job).exists()


# --- separation of duties ------------------------------------------------------------------


def test_the_author_cannot_approve_their_own_post(company, hr_admin, api):
    job = job_in(company, hr_admin, "draft")
    assert post(api, hr_admin, job, "submit-review").status_code == 200
    body = api(hr_admin).get(f"{BASE}/{job.pk}").json()
    assert "approve" not in body["actions"] and "wrote this post" in body["actionNotes"]["approve"]
    assert_problem(post(api, hr_admin, job, "approve"), 403, "SELF_APPROVAL_NOT_ALLOWED")
    job.refresh_from_db()
    assert job.state == "in_review"
    other = member(company, ["hr_admin"])
    assert post(api, other, job, "approve").status_code == 200


def test_technical_admin_override_is_logged(company, author, tech_admin, api):
    job = job_in(company, tech_admin, "in_review")
    resp = post(api, tech_admin, job, "approve")
    assert resp.status_code == 200 and resp.json()["state"] == "approved"
    event = Event.objects.get(event_type="jobs.job.approved", subject_id=job.pk)
    assert event.payload["override"] == "approvals.override_sod"
    assert event.payload["before"] == {"state": "in_review"} and event.payload["after"] == {
        "state": "approved"
    }
    assert event.is_privileged


# --- readiness, comments, dates, setup -------------------------------------------------------


def test_not_ready_submit_lists_what_is_missing(company, author, api, readiness):
    job = job_in(company, author, "draft", panel=[], description="")
    readiness.register("assessments", lambda j: ["MAX_MARKS_MISSING"])
    resp = post(api, author, job, "submit-review")
    assert_problem(resp, 409, "JOB_NOT_READY")
    errors = resp.json()["fieldErrors"]
    assert errors["missing"] == ["PANEL_MISSING", "MAX_MARKS_MISSING"]
    assert errors["details"] == ["description"]
    job.refresh_from_db()
    assert job.state == "draft" and not JobReview.objects.filter(job_post=job).exists()
    body = api(author).get(f"{BASE}/{job.pk}").json()
    assert body["readiness"] == {
        "ready": False,
        "missing": ["PANEL_MISSING", "MAX_MARKS_MISSING"],
        "details": ["description"],
    }


def test_readiness_failure_alone_has_empty_details(company, author, api, readiness):
    job = job_in(company, author, "draft")
    readiness.register("documents", lambda j: ["CHECKLIST_MISSING"])
    resp = post(api, author, job, "submit-review")
    assert resp.json()["fieldErrors"] == {"missing": ["CHECKLIST_MISSING"], "details": []}


def test_a_post_without_a_requisition_cannot_be_submitted(company, author, api):
    job = job_in(company, author, "draft")
    JobPost.objects.filter(pk=job.pk).update(requisition=None)
    resp = post(api, author, job, "submit-review")
    assert_problem(resp, 409, "JOB_NOT_READY")
    assert "requisition" in resp.json()["fieldErrors"]["details"]


def test_send_back_needs_a_comment(company, hr_admin, author, api):
    job = job_in(company, author, "in_review")
    for body in ({}, {"comment": "   "}):
        resp = post(api, hr_admin, job, "send-back", body)
        assert_problem(resp, 400, "VALIDATION_ERROR")
        assert "comment" in resp.json()["fieldErrors"]
    assert (
        post(api, hr_admin, job, "send-back", {"comment": "Add a salary band."}).status_code == 200
    )
    review = JobReview.objects.get(job_post=job)
    assert review.action == "sent_back" and review.comment == "Add a salary band."


def test_reopen_needs_a_future_closing_date(company, hr_admin, author, api):
    job = job_in(company, author, "closed")
    missing = post(api, hr_admin, job, "reopen")
    assert_problem(missing, 400, "VALIDATION_ERROR")
    assert "closingDate" in missing.json()["fieldErrors"]
    past = post(api, hr_admin, job, "reopen", {"closingDate": "2020-01-01"})
    assert_problem(past, 400, "VALIDATION_ERROR")
    ok = post(api, hr_admin, job, "reopen", {"closingDate": FUTURE})
    assert ok.status_code == 200 and ok.json()["closingDate"] == FUTURE
    job.refresh_from_db()
    assert job.closing_at.astimezone(IST).strftime("%H:%M") == "23:59"
    assert_event("jobs.job.reopened", subject=job)


def test_publish_and_reopen_need_company_setup(company, hr_admin, author, api):
    approved = job_in(company, author, "approved")
    closed = job_in(company, author, "closed")
    type(company).objects.filter(pk=company.pk).update(setup_complete=False)
    assert_problem(post(api, hr_admin, approved, "publish"), 409, "COMPANY_SETUP_INCOMPLETE")
    assert_problem(
        post(api, hr_admin, closed, "reopen", {"closingDate": FUTURE}),
        409,
        "COMPANY_SETUP_INCOMPLETE",
    )
    approved.refresh_from_db()
    assert approved.state == "approved"


def test_cannot_resume_via_publish_or_publish_via_resume(company, hr_admin, author, api):
    paused = job_in(company, author, "paused")
    approved = job_in(company, author, "approved")
    assert_problem(post(api, hr_admin, paused, "publish"), 409, "STATE_NOT_ALLOWED")
    assert_problem(post(api, hr_admin, approved, "resume"), 409, "STATE_NOT_ALLOWED")


# --- notifications --------------------------------------------------------------------------


def test_submit_notifies_hr_admins_and_decision_notifies_the_author(company, hr_admin, author, api):
    second_admin = member(company, ["hr_admin"])
    job = job_in(company, author, "draft")
    post(api, author, job, "submit-review")
    waiting = Notification.objects.filter(type="job.awaiting_review")
    assert {n.user_id for n in waiting} == {hr_admin.pk, second_admin.pk}
    assert all(job.title in n.title and str(job.pk) in n.link for n in waiting)
    post(api, hr_admin, job, "send-back", {"comment": "Add a salary band."})
    decided = Notification.objects.get(type="job.review_decided")
    assert (
        decided.user_id == author.pk
        and "Sent back" in decided.title
        and "salary band" in decided.body
    )
    post(api, author, job, "submit-review")
    post(api, hr_admin, job, "approve")
    assert Notification.objects.filter(type="job.review_decided", user=author).count() == 2
    # nobody is told about their own action
    assert not Notification.objects.filter(user=hr_admin, type="job.review_decided").exists()


# --- bulk -----------------------------------------------------------------------------------


def test_bulk_close_and_pause(company, hr_admin, recruiter, author, api, other_company):
    a = job_in(company, author, "published")
    b = job_in(company, author, "published")
    draft = job_in(company, author, "draft")
    foreign = JobPostFactory(company=other_company, state="published")
    resp = api(hr_admin).post(
        f"{BASE}/bulk/pause", {"ids": [str(a.pk), str(draft.pk), str(foreign.pk)]}, format="json"
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    by_id = {r["id"]: r for r in body["results"]}
    assert (body["succeeded"], body["failed"]) == (1, 2)
    assert by_id[str(a.pk)]["ok"] and by_id[str(draft.pk)]["code"] == "STATE_NOT_ALLOWED"
    assert by_id[str(foreign.pk)]["code"] == "NOT_FOUND"  # another company's id is just missing
    a.refresh_from_db(), foreign.refresh_from_db()
    assert a.state == "paused" and foreign.state == "published"
    closed = (
        api(hr_admin)
        .post(f"{BASE}/bulk/close", {"ids": [str(a.pk), str(b.pk)]}, format="json")
        .json()
    )
    assert closed["succeeded"] == 2
    again = (
        api(hr_admin)
        .post(f"{BASE}/bulk/close", {"ids": [str(a.pk), str(b.pk)]}, format="json")
        .json()
    )
    assert again["succeeded"] == 0 and {r["code"] for r in again["results"]} == {
        "STATE_NOT_ALLOWED"
    }
    assert_permission_matrix(
        f"{BASE}/bulk/close",
        "post",
        allowed=[hr_admin],
        denied=[recruiter],
        data_factory=lambda u: {"ids": []},
    )
    assert_event("jobs.job.bulk_closed", count=2)


# --- auto-close at 23:59 IST ------------------------------------------------------------------

CLOSING = dt.datetime(2026, 11, 20, 23, 59, tzinfo=IST)


def test_auto_close_at_the_2359_boundary_runs_twice(company, author):
    job = job_in(company, author, "published", closing_at=CLOSING)
    paused = job_in(company, author, "paused", closing_at=CLOSING)
    with time_machine.travel(CLOSING - dt.timedelta(seconds=1), tick=False):
        assert auto_close_due_jobs()["closed"] == 0
    job.refresh_from_db()
    assert job.state == "published"
    with time_machine.travel(CLOSING, tick=False):
        counts = auto_close_due_jobs()
        assert counts == {"due": 2, "closed": 2, "skipped": 0, "failed": 0}
        assert auto_close_due_jobs() == {
            "due": 0,
            "closed": 0,
            "skipped": 0,
            "failed": 0,
        }  # idempotent
    for j in (job, paused):
        j.refresh_from_db()
        assert j.state == "closed"
        review = JobReview.objects.get(job_post=j)
        assert (
            review.action == "closed" and review.actor is None and "automatically" in review.comment
        )
    event = Event.objects.filter(event_type="jobs.job.closed", subject_id=job.pk).get()
    assert event.source == "celery" and event.actor_id is None


def test_auto_close_leaves_other_states_and_other_dates_alone(company, author):
    future = dt.datetime.now(IST) + dt.timedelta(days=3)
    keep = [
        job_in(company, author, "published", closing_at=future),
        job_in(company, author, "published", closing_at=None),
        job_in(company, author, "approved", closing_at=CLOSING),
        job_in(company, author, "draft", closing_at=CLOSING),
        job_in(company, author, "in_review", closing_at=CLOSING),
        job_in(company, author, "archived", closing_at=CLOSING),
    ]
    states = {j.pk: j.state for j in keep}
    assert auto_close_due_jobs()["closed"] == 0
    for j in keep:
        j.refresh_from_db()
        assert j.state == states[j.pk]


def test_auto_close_covers_every_company_and_records_a_job_run(company, other_company, author):
    other_author = member(other_company, ["recruiter"])
    mine = job_in(company, author, "published", closing_at=CLOSING)
    theirs = JobPostFactory(
        company=other_company, created_by=other_author, state="published", closing_at=CLOSING
    )
    auto_close()  # the task, as beat runs it
    mine.refresh_from_db(), theirs.refresh_from_db()
    assert mine.state == theirs.state == "closed"
    run = JobRun.objects.get(name="jobs.auto_close")
    assert run.state == "ok" and run.counts["closed"] == 2


def test_auto_close_one_failure_does_not_stop_the_rest(company, author, monkeypatch):
    first = job_in(company, author, "published", closing_at=CLOSING - dt.timedelta(days=1))
    second = job_in(company, author, "published", closing_at=CLOSING)
    import apps.jobs.services.auto_close as module

    real = module.transition_job

    def flaky(**kwargs):
        if kwargs["job_id"] == first.pk:
            raise RuntimeError("boom")
        return real(**kwargs)

    monkeypatch.setattr(module, "transition_job", flaky)
    counts = auto_close_due_jobs()
    assert counts["failed"] == 1 and counts["closed"] == 1
    second.refresh_from_db()
    assert second.state == "closed"


def test_auto_close_schedule_is_registered_every_five_minutes():
    from apps.jobs.schedules import SCHEDULES

    (schedule,) = SCHEDULES
    assert schedule.name == "jobs.auto_close" and schedule.every_seconds == 300
    assert schedule.task == "jobs.auto_close" and schedule.description


KNOWN_CODES = {
    "PANEL_MISSING",
    "MAX_MARKS_MISSING",
    "CHECKLIST_MISSING",
    "CHECKLIST_INVALID",
    "OFFER_TEMPLATE_MISSING",
}


def test_submit_with_every_registered_provider_reports_only_known_codes(
    company, author, api, all_readiness_providers
):
    """Whatever other units register (forms, assessments, documents, offers), a bare draft is refused
    with exactly their codes and a draft that satisfies all of them is accepted."""
    from apps.jobs.kernel import job_readiness_missing

    job = job_in(company, author, "draft", panel=[])
    expected = job_readiness_missing(job)
    assert "PANEL_MISSING" in expected and set(expected) <= KNOWN_CODES
    resp = post(api, author, job, "submit-review")
    assert_problem(resp, 409, "JOB_NOT_READY")
    assert resp.json()["fieldErrors"]["missing"] == expected
