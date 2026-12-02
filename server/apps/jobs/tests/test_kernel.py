"""Job post state machine (CONTRACTS 5.2)."""

import datetime as dt
import itertools

import pytest
from django.utils import timezone

from apps.jobs.factories import JobPostFactory
from apps.jobs.kernel import (
    TRANSITIONS,
    increment_hired_count,
    job_readiness_missing,
    require_re_review,
    run_clone_hooks,
    transition_job,
)
from apps.jobs.models import JobPost, JobReview
from apps.requisitions.factories import member
from core import registries
from core.errors import DomainError, Forbidden, NotFound, StateNotAllowed, ValidationFailed
from core.models import Event
from core.tenancy import build_context, system_context
from core.testing.asserts import assert_runs_twice

pytestmark = pytest.mark.django_db

STATES = ["draft", "in_review", "approved", "published", "paused", "closed", "archived"]
FUTURE = dt.timedelta(days=10)


@pytest.fixture
def author(company):
    return member(company, ["recruiter"])


@pytest.fixture
def admin(company):
    return member(company, ["hr_admin"])


@pytest.fixture
def actx(admin, company):
    return build_context(admin, company)


@pytest.fixture
def job_in(company, author):
    def build(state="draft", **kwargs):
        return JobPostFactory(company=company, created_by=author, state=state, **kwargs)

    return build


@pytest.fixture(autouse=True)
def _kernel_providers_only():
    """Other apps register readiness providers (test set, checklist, offer template) and clone
    hooks. These tests are about the state machine, so they run with only the panel provider and
    no clone hooks; each test that needs more registers its own."""
    saved_ready = dict(registries.job_readiness._items)
    saved_hooks = dict(registries.job_clone_hooks._items)
    registries.job_readiness._items.clear()
    registries.job_readiness._items.update({k: v for k, v in saved_ready.items() if k == "jobs"})
    registries.job_clone_hooks._items.clear()
    yield
    registries.job_readiness._items.clear()
    registries.job_readiness._items.update(saved_ready)
    registries.job_clone_hooks._items.clear()
    registries.job_clone_hooks._items.update(saved_hooks)


@pytest.fixture
def readiness():
    """Snapshot and restore the job_readiness registry so a test can add fake providers."""
    saved = dict(registries.job_readiness._items)
    yield registries.job_readiness
    registries.job_readiness._items.clear()
    registries.job_readiness._items.update(saved)


@pytest.fixture
def clone_hooks():
    saved = dict(registries.job_clone_hooks._items)
    yield registries.job_clone_hooks
    registries.job_clone_hooks._items.clear()
    registries.job_clone_hooks._items.update(saved)


def go(job, to, ctx, **kwargs):
    kwargs.setdefault("comment", "Please add the panel details." if to == "draft" else "")
    return transition_job(job_id=job.pk, to_state=to, ctx=ctx, **kwargs)


ACTION_OF = TRANSITIONS


def test_the_table_is_the_brief():
    assert set(TRANSITIONS) == {
        ("draft", "in_review"),
        ("in_review", "approved"),
        ("in_review", "draft"),
        ("approved", "published"),
        ("published", "paused"),
        ("paused", "published"),
        ("published", "closed"),
        ("paused", "closed"),
        ("closed", "published"),
        ("draft", "archived"),
        ("closed", "archived"),
    }


@pytest.mark.parametrize(("from_state", "to_state"), sorted(TRANSITIONS))
def test_each_allowed_transition(job_in, actx, from_state, to_state):
    job = job_in(from_state)
    kwargs = {}
    if (from_state, to_state) == ("closed", "published"):
        kwargs["closing_at"] = timezone.now() + FUTURE
    done = go(job, to_state, actx, **kwargs)
    job.refresh_from_db()
    assert done.state == job.state == to_state
    action = TRANSITIONS[(from_state, to_state)]
    review = JobReview.objects.get(job_post=job)
    assert review.action == action and review.actor == actx.user
    assert Event.objects.filter(event_type=f"jobs.job.{action}", subject_id=job.pk).count() == 1
    if to_state == "published":
        assert job.published_at is not None


ILLEGAL = [(a, b) for a, b in itertools.product(STATES, STATES) if (a, b) not in TRANSITIONS]


@pytest.mark.parametrize(("from_state", "to_state"), ILLEGAL)
def test_each_illegal_transition_is_refused(job_in, actx, from_state, to_state):
    job = job_in(from_state)
    with pytest.raises(StateNotAllowed) as caught:
        go(job, to_state, actx, comment="x", closing_at=timezone.now() + FUTURE)
    assert caught.value.code == "STATE_NOT_ALLOWED" and caught.value.http_status == 409
    job.refresh_from_db()
    assert job.state == from_state
    assert not JobReview.objects.filter(job_post=job).exists()


def test_a_full_life(job_in, actx, company):
    job = job_in("draft")
    go(job, "in_review", actx)
    go(job, "approved", actx)
    go(job, "published", actx)
    go(job, "paused", actx)
    go(job, "published", actx)
    go(job, "closed", actx)
    go(job, "published", actx, closing_at=timezone.now() + FUTURE)
    go(job, "closed", actx)
    go(job, "archived", actx)
    actions = list(
        JobReview.objects.filter(job_post=job)
        .order_by("created_at", "id")
        .values_list("action", flat=True)
    )
    assert actions == [
        "submitted", "approved", "published", "paused", "published", "closed", "reopened",
        "closed", "archived",
    ]  # fmt: skip


# --- submit for review and readiness ---


def test_submit_needs_a_panel_of_two_active_users(job_in, actx, company):
    job = job_in("draft", panel=[member(company, ["panel_member"])])
    with pytest.raises(StateNotAllowed) as caught:
        go(job, "in_review", actx)
    assert caught.value.code == "JOB_NOT_READY"
    assert caught.value.field_errors == {"missing": ["PANEL_MISSING"]}
    job.refresh_from_db()
    assert job.state == "draft"


def test_inactive_panel_users_do_not_count(job_in, actx, company):
    inactive = member(company, ["panel_member"])
    inactive.status = "inactive"
    inactive.save()
    job = job_in("draft", panel=[member(company, ["panel_member"]), inactive])
    with pytest.raises(StateNotAllowed):
        go(job, "in_review", actx)


def test_readiness_collects_missing_codes_from_all_providers(job_in, actx, company, readiness):
    readiness.register("assessments", lambda job: ["MAX_MARKS_MISSING"])
    readiness.register("documents", lambda job: ["CHECKLIST_MISSING", "MAX_MARKS_MISSING"])
    readiness.register("offers", lambda job: [])
    job = job_in("draft", panel=[member(company, ["panel_member"])])
    assert job_readiness_missing(job) == ["PANEL_MISSING", "MAX_MARKS_MISSING", "CHECKLIST_MISSING"]
    with pytest.raises(StateNotAllowed) as caught:
        go(job, "in_review", actx)
    assert caught.value.code == "JOB_NOT_READY"
    assert caught.value.field_errors["missing"] == [
        "PANEL_MISSING",
        "MAX_MARKS_MISSING",
        "CHECKLIST_MISSING",
    ]


def test_ready_job_passes_when_every_provider_is_satisfied(job_in, actx, readiness):
    readiness.register("assessments", lambda job: [])
    job = job_in("draft")
    assert job_readiness_missing(job) == []
    assert go(job, "in_review", actx).state == "in_review"


def test_submit_needs_the_submit_permission(job_in, company):
    outsider_ctx = build_context(member(company, ["panel_member"]), company)
    with pytest.raises(Forbidden):
        go(job_in("draft"), "in_review", outsider_ctx)


# --- approve and separation of duties ---


def test_author_cannot_approve_their_own_post(company, admin, actx):
    own = JobPostFactory(company=company, created_by=admin, state="in_review")
    with pytest.raises(Forbidden) as caught:
        go(own, "approved", actx)
    assert caught.value.code == "SELF_APPROVAL_NOT_ALLOWED" and caught.value.http_status == 403
    own.refresh_from_db()
    assert own.state == "in_review"
    assert not JobReview.objects.filter(job_post=own).exists()


def test_another_hr_admin_may_approve(job_in, actx):
    job = job_in("in_review")
    assert go(job, "approved", actx).state == "approved"
    event = Event.objects.get(event_type="jobs.job.approved")
    assert "override" not in event.payload


def test_technical_admin_may_approve_their_own_post_and_it_is_logged(company, tech_admin):
    ta_ctx = build_context(tech_admin, company)
    own = JobPostFactory(company=company, created_by=tech_admin, state="in_review")
    assert go(own, "approved", ta_ctx).state == "approved"
    event = Event.objects.get(event_type="jobs.job.approved", subject_id=own.pk)
    assert event.payload["override"] == "approvals.override_sod"
    assert event.is_privileged
    assert "separation of duties" in JobReview.objects.get(job_post=own).comment


def test_technical_admin_approving_someone_elses_post_is_not_an_override(
    job_in, company, tech_admin
):
    job = job_in("in_review")
    go(job, "approved", build_context(tech_admin, company))
    assert "override" not in Event.objects.get(event_type="jobs.job.approved").payload


def test_system_cannot_approve(job_in, company):
    with pytest.raises(Forbidden):
        go(job_in("in_review"), "approved", system_context(company))


def test_recruiter_and_hiring_manager_cannot_approve_or_publish(job_in, company, author):
    rec_ctx = build_context(author, company)
    for state, target in (("in_review", "approved"), ("approved", "published")):
        with pytest.raises(Forbidden) as caught:
            go(job_in(state), target, rec_ctx)
        assert caught.value.code == "FORBIDDEN"


def test_send_back_needs_a_comment_and_returns_to_draft(job_in, actx):
    job = job_in("in_review")
    with pytest.raises(ValidationFailed) as caught:
        go(job, "draft", actx, comment="   ")
    assert "comment" in caught.value.field_errors
    done = go(job, "draft", actx, comment="Add salary range")
    assert done.state == "draft"
    review = JobReview.objects.get(job_post=job)
    assert review.action == "sent_back" and review.comment == "Add salary range"


# --- publish, pause, close, reopen, archive ---


def test_publish_sets_published_at(job_in, actx):
    job = job_in("approved")
    done = go(job, "published", actx)
    assert done.published_at is not None and done.state == "published"


def test_publish_in_a_company_with_incomplete_setup_is_409_company_setup_incomplete(
    job_in, actx, company
):
    type(company).objects.filter(pk=company.pk).update(setup_complete=False)
    job = job_in("approved")
    with pytest.raises(DomainError) as caught:
        go(job, "published", actx)
    assert caught.value.code == "COMPANY_SETUP_INCOMPLETE" and caught.value.http_status == 409
    job.refresh_from_db()
    assert job.state == "approved" and job.published_at is None
    assert not JobReview.objects.filter(job_post=job).exists()


def test_reopen_also_needs_the_company_setup(job_in, actx, company):
    type(company).objects.filter(pk=company.pk).update(setup_complete=False)
    job = job_in("closed")
    with pytest.raises(DomainError) as caught:
        go(job, "published", actx, closing_at=timezone.now() + FUTURE)
    assert caught.value.code == "COMPANY_SETUP_INCOMPLETE"


def test_publish_calls_require_setup_complete(job_in, actx, monkeypatch):
    calls = []
    monkeypatch.setattr("apps.jobs.kernel.require_setup_complete", lambda c: calls.append(c.pk))
    go(job_in("approved"), "published", actx)
    assert calls == [actx.company.pk]


def test_resume_keeps_published_at_and_is_logged_as_published_resumed(job_in, actx):
    job = job_in("published")
    first = job.published_at
    go(job, "paused", actx)
    resumed = go(job, "published", actx)
    assert resumed.published_at == first
    review = JobReview.objects.filter(job_post=job, action="published").get()
    assert "Resumed" in review.comment
    assert Event.objects.filter(event_type="jobs.job.published").get().payload["resumed"] is True


def test_reopen_needs_a_future_closing_date(job_in, actx):
    job = job_in("closed", closing_at=timezone.now() - dt.timedelta(days=1))
    with pytest.raises(ValidationFailed) as caught:
        go(job, "published", actx)
    assert "closing_at" in caught.value.field_errors
    with pytest.raises(ValidationFailed):
        go(job, "published", actx, closing_at=timezone.now() - dt.timedelta(hours=1))
    job.refresh_from_db()
    assert job.state == "closed"
    future = timezone.now() + FUTURE
    done = go(job, "published", actx, closing_at=future)
    assert done.state == "published" and done.closing_at == future
    assert JobReview.objects.filter(job_post=job, action="reopened").count() == 1


def test_reopen_with_a_future_date_already_on_the_post(job_in, actx):
    job = job_in("closed", closing_at=timezone.now() + FUTURE)
    assert go(job, "published", actx).state == "published"


def test_auto_close_by_the_system_has_no_actor(job_in, company):
    job = job_in("published", closing_at=timezone.now() - dt.timedelta(minutes=1))
    done = transition_job(job_id=job.pk, to_state="closed", ctx=system_context(company, "celery"))
    assert done.state == "closed"
    review = JobReview.objects.get(job_post=job)
    assert review.actor is None and review.action == "closed"
    assert Event.objects.get(event_type="jobs.job.closed").source == "celery"


# --- runs twice ---


@pytest.mark.parametrize(
    ("start", "to"),
    [
        ("draft", "in_review"),
        ("in_review", "approved"),
        ("approved", "published"),
        ("published", "paused"),
        ("published", "closed"),
        ("closed", "archived"),
    ],
)
def test_runs_twice(job_in, actx, start, to):
    job = job_in(start)
    assert_runs_twice(lambda: go(job, to, actx), code="STATE_NOT_ALLOWED", model=JobReview)
    assert JobReview.objects.filter(job_post=job).count() == 1


def test_stale_second_approver_is_refused(job_in, company, actx):
    job = job_in("in_review")
    other_admin = build_context(member(company, ["hr_admin"]), company)
    go(job, "approved", actx)
    with pytest.raises(StateNotAllowed):
        go(job, "approved", other_admin)  # the second admin acts on an old screen
    assert JobReview.objects.filter(job_post=job, action="approved").count() == 1


# --- require_re_review ---


@pytest.mark.parametrize("state", ["approved", "published", "paused"])
def test_require_re_review_sends_a_live_post_back(job_in, actx, state):
    job = job_in(state)
    require_re_review(job_id=job.pk, reason="Title changed", ctx=actx)
    job.refresh_from_db()
    assert job.state == "in_review"
    review = JobReview.objects.get(job_post=job)
    assert review.action == "auto_returned" and review.comment == "Title changed"
    assert Event.objects.filter(event_type="jobs.job.auto_returned", subject_id=job.pk).exists()


@pytest.mark.parametrize("state", ["draft", "in_review", "closed", "archived"])
def test_require_re_review_is_a_no_op_elsewhere(job_in, actx, state):
    job = job_in(state)
    require_re_review(job_id=job.pk, reason="x", ctx=actx)
    job.refresh_from_db()
    assert job.state == state and not JobReview.objects.filter(job_post=job).exists()


def test_require_re_review_runs_twice_without_a_second_row(job_in, actx):
    job = job_in("published")
    require_re_review(job_id=job.pk, reason="Edited", ctx=actx)
    require_re_review(job_id=job.pk, reason="Edited again", ctx=actx)
    assert JobReview.objects.filter(job_post=job).count() == 1


def test_a_re_reviewed_post_can_be_approved_and_published_again(job_in, actx, company):
    job = job_in("published")
    first_published = job.published_at
    require_re_review(job_id=job.pk, reason="Salary changed", ctx=actx)
    # the editor may not approve their own re-review (C14, review M1): another HR admin does
    with pytest.raises(Forbidden):
        go(job, "approved", actx)
    other = build_context(member(company, ["hr_admin"]), company)
    go(job, "approved", other)
    done = go(job, "published", other)
    assert done.published_at == first_published


# --- scoping, hired count, hooks ---


def test_another_companys_job_is_not_found(job_in, other_company, make_user):
    job = job_in("draft")
    stranger = make_user(company=other_company, roles=["hr_admin"])
    with pytest.raises(NotFound):
        go(job, "in_review", build_context(stranger, other_company))
    with pytest.raises(NotFound):
        require_re_review(job_id=job.pk, reason="x", ctx=build_context(stranger, other_company))
    job.refresh_from_db()
    assert job.state == "draft"


def test_unknown_job_is_not_found(actx):
    import uuid

    with pytest.raises(NotFound):
        transition_job(job_id=uuid.uuid4(), to_state="in_review", ctx=actx)


def test_increment_hired_count_is_a_row_locked_add_one(job_in):
    job = job_in("published")
    assert increment_hired_count(job.pk) == 1
    assert increment_hired_count(job.pk) == 2
    assert JobPost.objects.get(pk=job.pk).hired_count == 2


def test_clone_hooks_are_all_called(job_in, actx, clone_hooks):
    calls = []
    clone_hooks.register("forms", lambda **kw: calls.append(("forms", kw["new_job"].pk)))
    clone_hooks.register("offers", lambda **kw: calls.append(("offers", kw["new_job"].pk)))
    source, new = job_in("published"), job_in("draft")
    run_clone_hooks(source_job=source, new_job=new, ctx=actx)
    assert calls == [("forms", new.pk), ("offers", new.pk)]
