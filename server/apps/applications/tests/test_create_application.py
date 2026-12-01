"""create_application and status tokens (CONTRACTS 5.4)."""

import pytest
from django.db import connection

from apps.applications.factories import ApplicationFactory
from apps.applications.kernel import create_application, move_stage
from apps.applications.models import Answer, Application, StageMove
from apps.assessments.factories import make_document
from apps.candidates.factories import CandidateFactory
from apps.candidates.kernel import application_for_status_token, issue_status_token
from apps.forms.factories import (
    FormFactory,
    FormVersionFactory,
    application_schema,
    compensation_question,
)
from apps.jobs.factories import JobPostFactory
from core.crypto import decrypt_json, token_hash
from core.errors import Conflict, NotFound, ValidationFailed
from core.models import Document, Event
from core.tenancy import system_context

pytestmark = pytest.mark.django_db

PLAIN_Q = {
    "id": "qskills",
    "type": "paragraph",
    "label": "Skills",
    "required": False,
    "pii": "none",
}


@pytest.fixture
def job(company, department):
    return JobPostFactory(company=company, state="published", requisition__department=department)


@pytest.fixture
def version(job):
    form = FormFactory(job_post=job)
    return FormVersionFactory(
        form=form,
        version_no=1,
        schema=application_schema([PLAIN_Q, compensation_question()]),
    )


@pytest.fixture
def sctx(company):
    return system_context(company, "public")


def submit(job, version, sctx, candidate=None, **overrides):
    kwargs = dict(
        job_post=job,
        candidate=candidate or CandidateFactory(),
        form_version=version,
        answers={"qfullname": "Ravi Kumar", "qskills": "Audit", "qexpectedctc": {"amount": 750000}},
        documents={},
        submitted_ip="203.0.113.7",
        knockout_flags=[],
        ctx=sctx,
    )
    kwargs.update(overrides)
    return create_application(**kwargs)


def test_creates_an_application_at_applied_with_number_and_move(job, version, sctx, freeze_ist):
    freeze_ist("30-11-2026 10:00")
    app = submit(job, version, sctx)
    assert app.number == "VDTC-AUD-2026-0001"
    assert app.stage == "applied" and app.is_open and app.company_id == job.company_id
    assert app.submitted_ip == "203.0.113.7" and app.declaration_at is not None
    move = StageMove.objects.get(application=app)
    assert (move.from_stage, move.to_stage, move.source) == ("", "applied", "candidate.submit")
    assert move.actor is None
    assert Event.objects.filter(
        event_type="applications.application.submitted", subject_id=app.pk
    ).exists()


def test_numbers_count_per_company_department_and_year(job, version, sctx, freeze_ist):
    # Past dates only: uuid7 never steps back, so freezing in the future would push every later id
    # in the test run ahead of the real clock.
    freeze_ist("31-12-2025 10:00")
    assert submit(job, version, sctx).number == "VDTC-AUD-2025-0001"
    assert submit(job, version, sctx).number == "VDTC-AUD-2025-0002"
    freeze_ist("02-01-2026 10:00")
    assert submit(job, version, sctx).number == "VDTC-AUD-2026-0001"


def test_compensation_is_encrypted_and_plain_answers_are_plain(job, version, sctx):
    app = submit(job, version, sctx)
    ctc = Answer.objects.get(application=app, question_id="qexpectedctc")
    assert ctc.sensitive and ctc.value is None and ctc.value_enc
    with connection.cursor() as cur:
        cur.execute("SELECT value, value_enc FROM applications_answer WHERE id = %s", [ctc.pk])
        value, raw = cur.fetchone()
    assert value is None and b"750000" not in bytes(raw)
    assert decrypt_json(bytes(ctc.value_enc)) == {"amount": 750000}
    assert ctc.get_value(can_view_sensitive=True) == {"amount": 750000}
    assert ctc.get_value(can_view_sensitive=False) == "Hidden"
    skills = Answer.objects.get(application=app, question_id="qskills")
    assert not skills.sensitive and skills.value == "Audit" and skills.value_enc is None


def test_documents_are_attached_and_recorded_in_the_answer(job, version, sctx):
    doc = make_document(job.company, owner_type="application.pending", name="cv.pdf")
    app = submit(job, version, sctx, documents={"qresume": [doc.pk]})
    doc.refresh_from_db()
    assert doc.owner_id == app.pk and doc.owner_type == "application.resume"
    answer = Answer.objects.get(application=app, question_id="qresume")
    assert answer.value == [
        {"documentId": str(doc.pk), "filename": "cv.pdf", "sizeBytes": doc.size_bytes}
    ]
    assert Document.objects.get(pk=doc.pk).company_id == job.company_id


def test_a_document_of_another_company_is_refused_and_nothing_is_created(
    job, version, sctx, other_company
):
    foreign = make_document(other_company, owner_type="application.pending")
    from core.errors import DomainError

    with pytest.raises(DomainError) as caught:
        submit(job, version, sctx, documents={"qresume": [foreign.pk]})
    assert caught.value.code == "FILE_NOT_FOUND"


def test_unknown_question_id_is_refused(job, version, sctx):
    with pytest.raises(ValidationFailed) as caught:
        submit(job, version, sctx, answers={"qnope": "x"})
    assert "qnope" in caught.value.field_errors
    assert not Application.objects.exists()


def test_form_version_of_another_job_is_refused(job, version, sctx, company, department):
    other_job = JobPostFactory(
        company=company, state="published", requisition__department=department
    )
    with pytest.raises(ValidationFailed):
        submit(other_job, version, sctx)


def test_form_version_is_marked_used(job, version, sctx):
    assert version.used is False
    submit(job, version, sctx)
    version.refresh_from_db()
    assert version.used is True


def test_other_company_context_is_refused(job, version, other_company):
    with pytest.raises(NotFound):
        submit(job, version, system_context(other_company, "public"))


def test_knockout_flags_and_dedupe_key_follow_the_job_setting(job, version, sctx):
    flags = [{"questionId": "qskills", "label": "No audit experience"}]
    candidate = CandidateFactory()
    app = submit(job, version, sctx, candidate=candidate, knockout_flags=flags)
    assert app.knockout_flags == flags and app.dedupe_key == candidate.pk


def test_second_open_application_is_already_applied_when_setting_is_on(job, version, sctx):
    candidate = CandidateFactory()
    submit(job, version, sctx, candidate=candidate)
    with pytest.raises(Conflict) as caught:
        submit(job, version, sctx, candidate=candidate)
    assert caught.value.code == "ALREADY_APPLIED"
    assert Application.objects.filter(candidate=candidate).count() == 1


def test_already_applied_gives_the_number_back(job, version, sctx, freeze_ist):
    freeze_ist("30-11-2026 10:00")
    candidate = CandidateFactory()
    submit(job, version, sctx, candidate=candidate)  # 0001
    with pytest.raises(Conflict):
        submit(job, version, sctx, candidate=candidate)  # would have been 0002
    assert submit(job, version, sctx).number == "VDTC-AUD-2026-0002"  # no gap


def test_same_candidate_may_hold_two_open_applications_when_setting_is_off(
    company, department, sctx
):
    job = JobPostFactory(
        company=company,
        state="published",
        requisition__department=department,
        one_application_per_email=False,
    )
    version = FormVersionFactory(form=FormFactory(job_post=job), schema=application_schema())
    candidate = CandidateFactory()
    first = submit(job, version, sctx, candidate=candidate, answers={"qfullname": "A"})
    second = submit(job, version, sctx, candidate=candidate, answers={"qfullname": "A"})
    assert first.dedupe_key is None and second.dedupe_key is None
    assert first.pk != second.pk and first.number != second.number
    assert Application.objects.filter(job_post=job, candidate=candidate, is_open=True).count() == 2


def test_reapply_after_withdraw_is_allowed_on_the_data_side(job, version, sctx, hr_admin, ctx_for):
    candidate = CandidateFactory()
    first = submit(job, version, sctx, candidate=candidate)
    move_stage(
        application=first,
        to_stage="withdrawn",
        source="candidate.withdraw",
        ctx=ctx_for(hr_admin, job.company),
    )
    again = submit(job, version, sctx, candidate=candidate)
    assert again.pk != first.pk and again.is_open


def test_rejected_candidate_can_be_blocked_by_the_caller_only(job, version, sctx):
    """G01: after Rejected the caller (U20) refuses with REAPPLY_NOT_ALLOWED; the data layer allows
    it, so the kernel must not pretend to enforce that rule."""
    first = ApplicationFactory(job_post=job, stage="rejected", form_version=version)
    again = submit(job, version, sctx, candidate=first.candidate)
    assert again.is_open


# --- status tokens ---


def test_status_token_is_issued_once_stored_hashed_and_resolves(job, version, sctx):
    app = submit(job, version, sctx)
    raw = issue_status_token(app)
    assert raw and raw not in app.status_token_hash
    assert app.status_token_hash == token_hash(raw)
    assert Application.objects.get(pk=app.pk).status_token_hash == token_hash(raw)
    found = application_for_status_token(raw)
    assert found is not None and found.pk == app.pk
    assert not Application.objects.filter(status_token_hash=raw).exists()  # raw never stored


def test_issuing_again_rotates_the_token_and_kills_the_old_link(job, version, sctx):
    app = submit(job, version, sctx)
    first = issue_status_token(app)
    second = issue_status_token(app)  # nothing pending: a new token
    assert first != second
    assert application_for_status_token(first) is None
    assert application_for_status_token(second).pk == app.pk


def test_unknown_or_malformed_tokens_resolve_to_nothing():
    for raw in ("", None, "nope", "x" * 500, 123):
        assert application_for_status_token(raw) is None


@pytest.mark.django_db(transaction=True)
def test_concurrent_double_submit_creates_exactly_one_application(company, department):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import transaction

    job = JobPostFactory(company=company, state="published", requisition__department=department)
    version = FormVersionFactory(form=FormFactory(job_post=job), schema=application_schema())
    candidate = CandidateFactory()
    ctx = system_context(company, "public")

    def run(_):
        try:
            with transaction.atomic():
                create_application(
                    job_post=job,
                    candidate=candidate,
                    form_version=version,
                    answers={},
                    documents={},
                    submitted_ip=None,
                    knockout_flags=[],
                    ctx=ctx,
                )
            return "ok"
        except Conflict as exc:
            return exc.code
        finally:
            connection.close()

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(run, range(2)))
    assert results == ["ALREADY_APPLIED", "ok"]
    assert Application.objects.filter(job_post=job, candidate=candidate).count() == 1
