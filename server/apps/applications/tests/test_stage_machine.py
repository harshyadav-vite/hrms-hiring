"""The application stage machine (CONTRACTS 5.2): every allowed transition, every illegal pair,
wrong sources, restore, terminal stages, custom stages, runs-twice."""

import itertools

import pytest
from django.db import transaction

from apps.applications.factories import ApplicationFactory
from apps.applications.kernel import (
    CANDIDATE_LABELS,
    CORE_STAGES,
    allowed_source,
    candidate_label,
    lock_application,
    move_stage,
)
from apps.applications.models import Application, StageMove
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import RejectionReasonFactory
from apps.stages.factories import PipelineStageFactory, make_template
from core.errors import Conflict, NotFound, ValidationFailed
from core.models import Event
from core.testing.asserts import assert_runs_twice

pytestmark = pytest.mark.django_db

PRE = ["applied", "screening", "shortlisted"]
OPEN_STAGES = [*PRE, "interview", "documents", "offer"]
CLOSED = ["hired", "rejected", "withdrawn", "offer_declined"]
SOURCES = [
    "manual",
    "interviews.schedule",
    "documents.request",
    "documents.cancel",
    "offers.release",
    "offers.withdraw",
    "offers.accept",
    "offers.decline",
    "restore",
    "candidate.withdraw",
]
CUSTOM = "custom:00000000-0000-7000-8000-00000000c001"  # shape only; allowed_source is pure


def expected_allowed() -> set[tuple[str, str, str]]:
    """The transition table of the brief, written out independently of the implementation.
    ``rejected -> X`` (restore) is expressed per previous stage in ``restore_cases``."""
    allowed = set()
    pre = [*PRE, CUSTOM]
    for a, b in itertools.permutations(pre, 2):
        allowed.add((a, b, "manual"))
    allowed.add(("shortlisted", "interview", "interviews.schedule"))
    allowed.add((CUSTOM, "interview", "interviews.schedule"))
    allowed.add(("interview", "documents", "documents.request"))
    allowed.add(("documents", "interview", "documents.cancel"))
    allowed.add(("documents", "offer", "offers.release"))
    allowed.add(("offer", "documents", "offers.withdraw"))
    allowed.add(("offer", "hired", "offers.accept"))
    allowed.add(("offer", "offer_declined", "offers.decline"))
    for a in [*OPEN_STAGES, CUSTOM]:
        allowed.add((a, "rejected", "manual"))
        allowed.add((a, "withdrawn", "candidate.withdraw"))
    return allowed


ALL_STAGES = [*CORE_STAGES, CUSTOM]


def test_core_stage_list_is_the_contract():
    assert CORE_STAGES == (
        "applied",
        "screening",
        "shortlisted",
        "interview",
        "documents",
        "offer",
        "hired",
        "rejected",
        "withdrawn",
        "offer_declined",
    )
    assert CANDIDATE_LABELS["offer_declined"] == "Offer declined"
    assert CANDIDATE_LABELS["rejected"] == "Not selected"
    assert CANDIDATE_LABELS["documents"] == "Documents requested"


def test_table_matches_the_brief_for_every_pair_and_source():
    """The full 11 x 11 matrix (10 core stages + a custom one) against every source."""
    expected = expected_allowed()
    for a, b, source in itertools.product(ALL_STAGES, ALL_STAGES, SOURCES):
        if a == "rejected":
            continue  # restore depends on stage_before_rejection, tested below
        allowed = allowed_source(a, b) == source
        assert allowed == ((a, b, source) in expected), (a, b, source)


def test_every_pair_has_at_most_one_source_and_unlisted_pairs_none():
    expected = expected_allowed()
    by_pair: dict[tuple[str, str], set[str]] = {}
    for a, b, s in expected:
        by_pair.setdefault((a, b), set()).add(s)
    for a, b in itertools.product(ALL_STAGES, ALL_STAGES):
        if a == "rejected":
            continue
        got = allowed_source(a, b)
        if (a, b) in by_pair:
            assert {got} == by_pair[(a, b)]
        else:
            assert got is None, (a, b)


@pytest.mark.parametrize("previous", [*OPEN_STAGES, CUSTOM])
def test_restore_is_only_to_the_stage_before_rejection(previous):
    for target in ALL_STAGES:
        got = allowed_source("rejected", target, previous)
        assert got == ("restore" if target == previous else None), (previous, target)
    assert allowed_source("rejected", "screening", "") is None


@pytest.mark.parametrize("stage", ["hired", "withdrawn", "offer_declined"])
def test_terminal_stages_have_no_exit(stage):
    for target in ALL_STAGES:
        assert allowed_source(stage, target, "screening") is None


# --- database-level behaviour ---


@pytest.fixture
def ctx(company, hr_admin, ctx_for):
    return ctx_for(hr_admin, company)


@pytest.fixture
def make_app(company, department):
    job = JobPostFactory(company=company, state="published", requisition__department=department)

    def build(stage="applied", **kwargs):
        if stage == "rejected":
            kwargs.setdefault("stage_before_rejection", "screening")
        return ApplicationFactory(job_post=job, stage=stage, **kwargs)

    build.job = job
    return build


def needs_reason(to_stage, source):
    return to_stage == "rejected" or source == "restore"


ALLOWED_CASES = sorted(
    (a, b, s)
    for a, b, s in expected_allowed()
    if CUSTOM not in (a, b)  # custom stages need real rows: tested separately
)


@pytest.mark.parametrize(("from_stage", "to_stage", "source"), ALLOWED_CASES)
def test_each_allowed_transition_works(make_app, ctx, from_stage, to_stage, source):
    app = make_app(from_stage)
    move = move_stage(
        application=app,
        to_stage=to_stage,
        source=source,
        ctx=ctx,
        reason="because" if needs_reason(to_stage, source) else "",
    )
    app.refresh_from_db()
    assert app.stage == to_stage
    assert app.is_open == (to_stage not in CLOSED)
    assert (move.from_stage, move.to_stage, move.source) == (from_stage, to_stage, source)
    assert move.actor == ctx.user
    assert StageMove.objects.filter(application=app).count() == 1
    assert (
        Event.objects.filter(
            event_type="applications.application.stage_changed", subject_id=app.pk
        ).count()
        == 1
    )
    if to_stage == "rejected":
        assert app.stage_before_rejection == from_stage
    if to_stage == "withdrawn":
        assert app.withdrawn_at is not None


ILLEGAL_PAIRS = sorted(
    (a, b)
    for a, b in itertools.product(CORE_STAGES, CORE_STAGES)
    if a != b and a != "rejected" and not any((a, b, s) in expected_allowed() for s in SOURCES)
)
REJECTED_ILLEGAL = [b for b in CORE_STAGES if b not in ("rejected", "screening")]


@pytest.mark.parametrize(("from_stage", "to_stage"), ILLEGAL_PAIRS)
def test_each_illegal_pair_is_refused_under_every_source(make_app, ctx, from_stage, to_stage):
    app = make_app(from_stage)
    for source in SOURCES:
        with pytest.raises(Conflict) as caught, transaction.atomic():
            move_stage(application=app, to_stage=to_stage, source=source, ctx=ctx, reason="x")
        assert caught.value.code == "STAGE_TRANSITION_NOT_ALLOWED"
        assert caught.value.http_status == 409
    app.refresh_from_db()
    assert app.stage == from_stage
    assert not StageMove.objects.filter(application=app).exists()


@pytest.mark.parametrize("to_stage", REJECTED_ILLEGAL)
def test_rejected_can_only_go_back_to_where_it_was(make_app, ctx, to_stage):
    app = make_app("rejected")  # was in screening
    with pytest.raises(Conflict) as caught:
        move_stage(application=app, to_stage=to_stage, source="restore", ctx=ctx, reason="x")
    assert caught.value.code == "STAGE_TRANSITION_NOT_ALLOWED"


@pytest.mark.parametrize(
    ("from_stage", "to_stage", "right_source"),
    [c for c in ALLOWED_CASES],
)
def test_wrong_source_is_refused(make_app, ctx, from_stage, to_stage, right_source):
    app = make_app(from_stage)
    for source in SOURCES:
        if source == right_source:
            continue
        with pytest.raises(Conflict) as caught, transaction.atomic():
            move_stage(application=app, to_stage=to_stage, source=source, ctx=ctx, reason="x")
        assert caught.value.code == "STAGE_TRANSITION_NOT_ALLOWED"
    with pytest.raises(Conflict):
        move_stage(application=app, to_stage=to_stage, source="made.up", ctx=ctx, reason="x")
    app.refresh_from_db()
    assert app.stage == from_stage


def test_same_stage_is_already_in_stage_for_every_stage(make_app, ctx):
    for stage in CORE_STAGES:
        app = make_app(stage)
        with pytest.raises(Conflict) as caught, transaction.atomic():
            move_stage(application=app, to_stage=stage, source="manual", ctx=ctx, reason="x")
        assert caught.value.code == "ALREADY_IN_STAGE"


def test_unknown_target_stage_is_refused(make_app, ctx):
    app = make_app()
    for bad in ("nonsense", "custom:", "custom:not-a-uuid", ""):
        with pytest.raises(Conflict) as caught, transaction.atomic():
            move_stage(application=app, to_stage=bad, source="manual", ctx=ctx)
        assert caught.value.code == "STAGE_TRANSITION_NOT_ALLOWED"


def test_reject_and_restore_need_a_reason(make_app, ctx):
    app = make_app("screening")
    with pytest.raises(ValidationFailed) as caught:
        move_stage(application=app, to_stage="rejected", source="manual", ctx=ctx, reason="  ")
    assert caught.value.code == "VALIDATION_ERROR" and "reason" in caught.value.field_errors
    app.refresh_from_db()
    assert app.stage == "screening"

    rejected = make_app("rejected")
    with pytest.raises(ValidationFailed):
        move_stage(application=rejected, to_stage="screening", source="restore", ctx=ctx)


def test_reject_records_reason_row_and_restore_returns_and_clears(make_app, ctx, company):
    reason = RejectionReasonFactory(company=company)
    app = make_app("shortlisted")
    move_stage(
        application=app,
        to_stage="rejected",
        source="manual",
        ctx=ctx,
        reason="Not enough experience",
        rejection_reason=reason,
    )
    app.refresh_from_db()
    assert app.stage == "rejected" and app.is_open is False
    assert app.stage_before_rejection == "shortlisted" and app.rejection_reason == reason

    move_stage(
        application=app, to_stage="shortlisted", source="restore", ctx=ctx, reason="Reconsidered"
    )
    app.refresh_from_db()
    assert app.stage == "shortlisted" and app.is_open is True
    assert app.stage_before_rejection == "" and app.rejection_reason is None
    moves = list(StageMove.objects.filter(application=app).order_by("created_at", "id"))
    assert [(m.from_stage, m.to_stage) for m in moves] == [
        ("shortlisted", "rejected"),
        ("rejected", "shortlisted"),
    ]


def test_reject_from_every_open_stage_and_restore_to_it(make_app, ctx):
    for stage in OPEN_STAGES:
        app = make_app(stage)
        move_stage(application=app, to_stage="rejected", source="manual", ctx=ctx, reason="No")
        move_stage(application=app, to_stage=stage, source="restore", ctx=ctx, reason="Yes")
        app.refresh_from_db()
        assert app.stage == stage and app.is_open


def test_runs_twice_second_identical_move_is_already_in_stage(make_app, ctx):
    app = make_app("screening")

    def do():
        move_stage(application=app, to_stage="shortlisted", source="manual", ctx=ctx)

    assert_runs_twice(do, code="ALREADY_IN_STAGE", model=StageMove)
    assert StageMove.objects.filter(application=app).count() == 1


def test_runs_twice_with_a_stale_instance_cannot_double_move(make_app, ctx):
    app = make_app("screening")
    stale = Application.objects.get(pk=app.pk)  # read before the first move
    move_stage(application=app, to_stage="shortlisted", source="manual", ctx=ctx)
    with pytest.raises(Conflict) as caught:
        move_stage(application=stale, to_stage="shortlisted", source="manual", ctx=ctx)
    assert caught.value.code == "ALREADY_IN_STAGE"
    assert StageMove.objects.filter(application=app).count() == 1


def test_caller_instance_is_kept_in_step(make_app, ctx):
    app = make_app("screening")
    move_stage(application=app, to_stage="rejected", source="manual", ctx=ctx, reason="No")
    assert app.stage == "rejected" and app.is_open is False
    assert app.stage_before_rejection == "screening"


def test_hired_increments_hired_count_once_and_other_moves_do_not(make_app, ctx):
    job = make_app.job
    app = make_app("offer")
    move_stage(application=app, to_stage="hired", source="offers.accept", ctx=ctx)
    job.refresh_from_db()
    assert job.hired_count == 1 and app.is_open is False
    with pytest.raises(Conflict):
        move_stage(application=app, to_stage="hired", source="offers.accept", ctx=ctx)
    job.refresh_from_db()
    assert job.hired_count == 1
    other = make_app("offer")
    move_stage(application=other, to_stage="offer_declined", source="offers.decline", ctx=ctx)
    job.refresh_from_db()
    assert job.hired_count == 1


def test_event_carries_before_after_source_reason(make_app, ctx):
    app = make_app("screening")
    move_stage(application=app, to_stage="rejected", source="manual", ctx=ctx, reason="Gaps")
    event = Event.objects.get(event_type="applications.application.stage_changed")
    assert event.payload["before"] == {"stage": "screening"}
    assert event.payload["after"] == {"stage": "rejected"}
    assert event.payload["source"] == "manual" and event.payload["reason"] == "Gaps"
    assert event.company_id == app.company_id and event.actor_id == ctx.user.pk


def test_application_of_another_company_is_not_found(make_app, ctx, other_company, make_user):
    from core.tenancy import build_context

    stranger = make_user(company=other_company, roles=["hr_admin"])
    other_ctx = build_context(stranger, other_company)
    app = make_app("screening")
    with pytest.raises(NotFound):
        move_stage(application=app, to_stage="shortlisted", source="manual", ctx=other_ctx)
    app.refresh_from_db()
    assert app.stage == "screening"


def test_lock_application_of_unknown_id_is_not_found():
    import uuid

    with pytest.raises(NotFound):
        lock_application(uuid.uuid4())


# --- custom sub-stages (H01) ---


def test_custom_stage_moves_both_ways_and_to_interview(make_app, ctx, company):
    stage = PipelineStageFactory(company=company)
    make_template(company, stage)
    key = f"custom:{stage.pk}"
    app = make_app("applied")
    move_stage(application=app, to_stage=key, source="manual", ctx=ctx)
    assert app.stage == key and app.is_open
    move_stage(application=app, to_stage="screening", source="manual", ctx=ctx)
    move_stage(application=app, to_stage=key, source="manual", ctx=ctx)
    move_stage(application=app, to_stage="interview", source="interviews.schedule", ctx=ctx)
    assert app.stage == "interview"


def test_custom_stage_can_be_rejected_and_withdrawn_and_restored(make_app, ctx, company):
    stage = PipelineStageFactory(company=company)
    key = f"custom:{stage.pk}"
    app = make_app(key)
    move_stage(application=app, to_stage="rejected", source="manual", ctx=ctx, reason="No")
    assert app.stage_before_rejection == key
    move_stage(application=app, to_stage=key, source="restore", ctx=ctx, reason="Yes")
    assert app.stage == key
    move_stage(application=app, to_stage="withdrawn", source="candidate.withdraw", ctx=ctx)
    assert app.is_open is False


def test_custom_stage_must_exist_be_active_and_belong_to_the_company(
    make_app, ctx, company, other_company
):
    app = make_app("applied")
    inactive = PipelineStageFactory(company=company, active=False)
    foreign = PipelineStageFactory(company=other_company)
    for key in (
        f"custom:{inactive.pk}",
        f"custom:{foreign.pk}",
        "custom:00000000-0000-7000-8000-0000000000aa",
    ):
        with pytest.raises(Conflict) as caught, transaction.atomic():
            move_stage(application=app, to_stage=key, source="manual", ctx=ctx)
        assert caught.value.code == "STAGE_TRANSITION_NOT_ALLOWED"
    app.refresh_from_db()
    assert app.stage == "applied"


def test_restore_into_a_stage_switched_off_since_still_works(make_app, ctx, company):
    stage = PipelineStageFactory(company=company)
    key = f"custom:{stage.pk}"
    app = make_app(key)
    move_stage(application=app, to_stage="rejected", source="manual", ctx=ctx, reason="No")
    stage.active = False
    stage.save()
    move_stage(application=app, to_stage=key, source="restore", ctx=ctx, reason="Back")
    assert app.stage == key


def test_candidate_label_for_custom_stage_uses_its_own_label(company):
    stage = PipelineStageFactory(company=company, candidate_label="Being assessed")
    assert candidate_label(f"custom:{stage.pk}") == "Being assessed"
    assert candidate_label("custom:00000000-0000-7000-8000-0000000000aa") == "Under review"
    assert candidate_label("interview") == "Interview"
    assert candidate_label("hired") == "Hired"


@pytest.mark.django_db(transaction=True)
def test_move_stage_outside_a_transaction_is_refused(company, department, hr_admin, ctx_for):
    job = JobPostFactory(company=company, state="published", requisition__department=department)
    app = ApplicationFactory(job_post=job)
    with pytest.raises(RuntimeError):
        move_stage(
            application=app, to_stage="screening", source="manual", ctx=ctx_for(hr_admin, company)
        )
