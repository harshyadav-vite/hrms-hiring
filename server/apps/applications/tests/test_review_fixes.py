"""Review fixes C7: restore race, rejection reason ownership, TRUNCATE guards."""

import pytest
from django.db import IntegrityError, NotSupportedError, connection, transaction

from apps.applications.factories import ApplicationFactory
from apps.applications.kernel import move_stage
from apps.applications.models import StageMove
from apps.requisitions.factories import RejectionReasonFactory
from core.errors import Conflict, ValidationFailed

pytestmark = pytest.mark.django_db


@pytest.fixture
def ctx(company, hr_admin, ctx_for):
    return ctx_for(hr_admin, company)


# --- M1: restore while the candidate has a new open application ---


def test_restore_after_the_candidate_applied_again_is_a_409_not_a_500(company, ctx):
    from apps.jobs.factories import JobPostFactory

    job = JobPostFactory(company=company, state="published")
    first = ApplicationFactory(job_post=job, stage="screening")
    move_stage(application=first, to_stage="rejected", source="manual", ctx=ctx, reason="No")
    again = ApplicationFactory(job_post=job, candidate=first.candidate, stage="applied")
    assert again.is_open
    before = StageMove.objects.count()
    with pytest.raises(Conflict) as caught:
        move_stage(
            application=first, to_stage="screening", source="restore", ctx=ctx, reason="Back"
        )
    assert caught.value.code == "ALREADY_APPLIED" and caught.value.http_status == 409
    first.refresh_from_db()
    assert first.stage == "rejected" and first.is_open is False
    assert StageMove.objects.count() == before  # nothing was written
    # the transaction is still usable afterwards (the refusal ran in a savepoint)
    assert ApplicationFactory().pk


def test_restore_works_when_the_new_application_was_closed_again(company, ctx):
    from apps.jobs.factories import JobPostFactory

    job = JobPostFactory(company=company, state="published")
    first = ApplicationFactory(job_post=job, stage="screening")
    move_stage(application=first, to_stage="rejected", source="manual", ctx=ctx, reason="No")
    second = ApplicationFactory(job_post=job, candidate=first.candidate)
    move_stage(application=second, to_stage="withdrawn", source="candidate.withdraw", ctx=ctx)
    move_stage(application=first, to_stage="screening", source="restore", ctx=ctx, reason="Back")
    assert first.stage == "screening"


def test_restore_is_fine_when_the_job_allows_several_open_applications(company, ctx):
    from apps.jobs.factories import JobPostFactory

    job = JobPostFactory(company=company, state="published", one_application_per_email=False)
    first = ApplicationFactory(job_post=job, stage="screening")
    move_stage(application=first, to_stage="rejected", source="manual", ctx=ctx, reason="No")
    ApplicationFactory(job_post=job, candidate=first.candidate)
    move_stage(application=first, to_stage="screening", source="restore", ctx=ctx, reason="Back")
    assert first.is_open


# --- L3: the rejection reason must be this company's and active ---


def test_rejection_reason_must_belong_to_the_company_and_be_active(company, other_company, ctx):
    app = ApplicationFactory(job_post__company=company, stage="screening")
    foreign = RejectionReasonFactory(company=other_company)
    inactive = RejectionReasonFactory(company=company, status="inactive")
    for bad in (foreign, inactive):
        with pytest.raises(ValidationFailed) as caught, transaction.atomic():
            move_stage(
                application=app,
                to_stage="rejected",
                source="manual",
                ctx=ctx,
                reason="No",
                rejection_reason=bad,
            )
        assert "rejectionReason" in caught.value.field_errors
    app.refresh_from_db()
    assert app.stage == "screening" and not StageMove.objects.filter(application=app).exists()
    good = RejectionReasonFactory(company=company)
    move_stage(
        application=app,
        to_stage="rejected",
        source="manual",
        ctx=ctx,
        reason="No",
        rejection_reason=good,
    )
    app.refresh_from_db()
    assert app.rejection_reason == good


# --- M2: TRUNCATE is refused on every protected table, even for the superuser ---

PROTECTED = [
    "applications_stagemove",
    "jobs_jobreview",
    "assessments_assessmentresult",
    "interviews_interviewdecision",
    "interviews_negotiatedsalary",
    "forms_formversion",
    "offers_offerletter",
]


@pytest.mark.parametrize("table", PROTECTED)
def test_truncate_is_refused_on_protected_tables(table):
    for statement in (f"TRUNCATE {table}", f"TRUNCATE {table} CASCADE"):
        with (
            pytest.raises((IntegrityError, NotSupportedError)),
            transaction.atomic(),
            connection.cursor() as cur,
        ):
            cur.execute("SET LOCAL hrms.allow_truncate = 'off'")  # as in production
            cur.execute(statement)
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("SET LOCAL hrms.allow_truncate = 'off'")
        cur.execute(f"TRUNCATE {table} CASCADE")


def test_every_protected_table_has_the_truncate_trigger():
    with connection.cursor() as cur:
        cur.execute(
            "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "WHERE t.tgname LIKE %s AND NOT t.tgisinternal",
            ["%_no_truncate"],
        )
        guarded = {row[0] for row in cur.fetchall()}
    assert set(PROTECTED) <= guarded


def test_the_test_session_may_truncate_so_pytest_can_flush():
    with connection.cursor() as cur:
        cur.execute("SELECT current_setting('hrms.allow_truncate', true)")
        assert cur.fetchone()[0] == "on"
