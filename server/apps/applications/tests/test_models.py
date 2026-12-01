import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.applications.factories import (
    AnswerFactory,
    ApplicationFactory,
    ApplicationTagFactory,
    NoteFactory,
    StageMoveFactory,
    TagFactory,
)
from apps.applications.models import HIDDEN_VALUE, Answer, StageMove
from apps.candidates.factories import CandidateFactory
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import CompanyFactory
from core.errors import StateNotAllowed

pytestmark = pytest.mark.django_db


def refused(app, **changes):
    for key, value in changes.items():
        setattr(app, key, value)
    with pytest.raises(IntegrityError), transaction.atomic():
        app.save()


def test_factory_application_is_consistent():
    app = ApplicationFactory()
    assert app.stage == "applied" and app.is_open and app.company_id == app.job_post.company_id
    assert app.form_version.form.job_post_id == app.job_post_id


def test_number_and_status_token_hash_are_unique():
    first = ApplicationFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        ApplicationFactory(number=first.number)
    with pytest.raises(IntegrityError), transaction.atomic():
        ApplicationFactory(status_token_hash=first.status_token_hash)


def test_one_open_application_per_candidate_and_job_when_setting_is_on():
    first = ApplicationFactory()
    assert first.job_post.one_application_per_email
    with pytest.raises(IntegrityError), transaction.atomic():
        ApplicationFactory(job_post=first.job_post, candidate=first.candidate)
    # another candidate, or another job, is fine
    ApplicationFactory(job_post=first.job_post)
    ApplicationFactory(candidate=first.candidate)


def test_two_open_applications_allowed_when_setting_is_off():
    job = JobPostFactory(state="published", one_application_per_email=False)
    candidate = CandidateFactory()
    one = ApplicationFactory(job_post=job, candidate=candidate)
    two = ApplicationFactory(job_post=job, candidate=candidate)
    assert one.dedupe_key is None and two.dedupe_key is None
    assert job.applications.filter(candidate=candidate, is_open=True).count() == 2


def test_closed_application_does_not_block_a_new_one_data_side_g01():
    first = ApplicationFactory(stage="withdrawn")
    assert first.is_open is False
    again = ApplicationFactory(job_post=first.job_post, candidate=first.candidate)
    assert again.is_open


def test_dedupe_key_must_be_the_candidate_or_null():
    app = ApplicationFactory()
    refused(app, dedupe_key=CandidateFactory().pk)


def test_stage_must_be_a_core_stage_or_custom():
    refused(ApplicationFactory(), stage="nonsense")
    refused(ApplicationFactory(), stage="custom:")
    refused(ApplicationFactory(), stage="custom:not-a-uuid")
    ApplicationFactory(stage="custom:0194f0e0-0000-7000-8000-000000000001")


def test_is_open_must_match_the_stage():
    refused(ApplicationFactory(), is_open=False)  # applied but marked closed
    for stage in ("hired", "withdrawn", "offer_declined"):
        with pytest.raises(IntegrityError), transaction.atomic():
            ApplicationFactory(stage=stage, is_open=True)


def test_rejected_needs_a_previous_stage_and_withdrawn_a_date():
    with pytest.raises(IntegrityError), transaction.atomic():
        ApplicationFactory(stage="rejected", stage_before_rejection="")
    with pytest.raises(IntegrityError), transaction.atomic():
        ApplicationFactory(stage="withdrawn", withdrawn_at=None)


def test_answer_unique_per_question_and_sensitive_never_plaintext():
    app = ApplicationFactory()
    AnswerFactory(application=app, question_id="q1")
    with pytest.raises(IntegrityError), transaction.atomic():
        AnswerFactory(application=app, question_id="q1")
    with pytest.raises(IntegrityError), transaction.atomic():
        AnswerFactory(application=app, question_id="q2", sensitive=True, value="plain")
    with pytest.raises(IntegrityError), transaction.atomic():
        Answer.objects.create(application=app, question_id="q3", value=None, value_enc=b"x")


def test_answer_helpers_encrypt_sensitive_values():
    app = ApplicationFactory()
    answer = Answer(application=app, question_id="qctc")
    answer.set_value({"amount": 750000}, sensitive=True)
    answer.save()
    assert answer.value is None and answer.value_enc
    with connection.cursor() as cur:
        cur.execute("SELECT value_enc FROM applications_answer WHERE id = %s", [answer.pk])
        raw = bytes(cur.fetchone()[0])
    assert b"750000" not in raw
    fresh = Answer.objects.get(pk=answer.pk)
    assert fresh.get_value(can_view_sensitive=True) == {"amount": 750000}
    assert fresh.get_value(can_view_sensitive=False) == HIDDEN_VALUE
    plain = Answer(application=app, question_id="qplain")
    plain.set_value("hello", sensitive=False)
    plain.save()
    assert plain.get_value(can_view_sensitive=False) == "hello" and plain.value_enc is None


def test_stage_move_is_append_only_in_orm_and_database():
    move = StageMoveFactory()
    move.reason = "x"
    with pytest.raises(StateNotAllowed):
        move.save()
    with pytest.raises(StateNotAllowed):
        move.delete()
    with pytest.raises(StateNotAllowed):
        StageMove.objects.all().update(reason="x")
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE applications_stagemove SET reason = 'x' WHERE id = %s", [move.pk])
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("DELETE FROM applications_stagemove WHERE id = %s", [move.pk])


def test_stage_move_source_is_checked():
    with pytest.raises(IntegrityError), transaction.atomic():
        StageMoveFactory(source="made-up")


def test_note_body_is_encrypted_at_rest():
    note = NoteFactory(body="Asked for 9 lakh, flexible")
    with connection.cursor() as cur:
        cur.execute("SELECT body FROM applications_note WHERE id = %s", [note.pk])
        raw = bytes(cur.fetchone()[0])
    assert b"lakh" not in raw
    assert type(note).objects.get(pk=note.pk).body == "Asked for 9 lakh, flexible"


def test_tag_unique_per_company_and_pair_unique():
    company = CompanyFactory()
    TagFactory(company=company, name="strong")
    TagFactory(company=CompanyFactory(), name="strong")
    with pytest.raises(IntegrityError), transaction.atomic():
        TagFactory(company=company, name="strong")
    link = ApplicationTagFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        ApplicationTagFactory(application=link.application, tag=link.tag)


def test_withdrawn_at_is_set_by_the_factory_for_withdrawn():
    app = ApplicationFactory(stage="withdrawn")
    assert app.withdrawn_at <= timezone.now()
