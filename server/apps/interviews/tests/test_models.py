import datetime as dt
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.interviews.factories import (
    InterviewBatchFactory,
    InterviewDecisionFactory,
    InterviewFactory,
    NegotiatedSalaryFactory,
)
from apps.interviews.kernel import last_round_no, latest_decision
from apps.interviews.models import InterviewDecision, NegotiatedSalary
from apps.jobs.factories import JobPostFactory
from core.errors import StateNotAllowed

pytestmark = pytest.mark.django_db


def test_batch_round_and_mode_checked():
    InterviewBatchFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        InterviewBatchFactory(round_no=0)
    with pytest.raises(IntegrityError), transaction.atomic():
        InterviewBatchFactory(mode="phone")


def test_interview_defaults_and_checks():
    interview = InterviewFactory()
    assert interview.candidate_response == "awaiting" and interview.attendance is None
    assert interview.response_source is None and interview.sequence == 0
    for bad in (
        {"duration_minutes": 0},
        {"mode": "phone"},
        {"state": "done"},
        {"candidate_response": "maybe"},
        {"attendance": "late"},
        {"response_source": "robot"},
        {"round_no": 0},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            InterviewFactory(**bad)


def test_an_answer_needs_time_and_source():
    with pytest.raises(IntegrityError), transaction.atomic():
        InterviewFactory(candidate_response="confirmed")
    InterviewFactory(
        candidate_response="declined",
        response_reason="Need another date",
        responded_at=timezone.now(),
        response_source="candidate",
    )


def test_one_live_interview_per_application_and_round():
    app = ApplicationFactory(stage="interview")
    first = InterviewFactory(application=app, round_no=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        InterviewFactory(application=app, round_no=1)
    InterviewFactory(application=app, round_no=2)  # another round
    first.state = "cancelled"
    first.save()
    InterviewFactory(application=app, round_no=1)  # after a cancel, schedule again
    InterviewFactory(application=app, round_no=1, state="cancelled")  # cancelled ones pile up


def test_decision_checks_score_required_and_decision_values():
    InterviewDecisionFactory()
    for bad in ({"score": None}, {"score": Decimal("-1")}, {"decision": "maybe"}, {"round_no": 0}):
        with pytest.raises(IntegrityError), transaction.atomic():
            InterviewDecisionFactory(**bad)


def test_decision_change_is_a_new_row_with_a_reason_no_forks():
    first = InterviewDecisionFactory(decision="on_hold")
    with pytest.raises(IntegrityError), transaction.atomic():  # a second root
        InterviewDecisionFactory(interview=first.interview)
    with pytest.raises(IntegrityError), transaction.atomic():  # no reason
        InterviewDecisionFactory(interview=first.interview, supersedes=first)
    second = InterviewDecisionFactory(
        interview=first.interview, supersedes=first, change_reason="Reconsidered"
    )
    with pytest.raises(IntegrityError), transaction.atomic():  # fork
        InterviewDecisionFactory(interview=first.interview, supersedes=first, change_reason="Again")
    assert InterviewDecision.objects.get(supersedes=first) == second


def test_decision_is_append_only_and_note_is_encrypted():
    decision = InterviewDecisionFactory(note="Asked about 9 lakh")
    decision.decision = "not_qualified"
    with pytest.raises(StateNotAllowed):
        decision.save()
    with pytest.raises(StateNotAllowed):
        InterviewDecision.objects.all().delete()
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute(
            "UPDATE interviews_interviewdecision SET score = 1 WHERE id = %s", [decision.pk]
        )
    with connection.cursor() as cur:
        cur.execute("SELECT note FROM interviews_interviewdecision WHERE id = %s", [decision.pk])
        raw = bytes(cur.fetchone()[0])
    assert b"lakh" not in raw
    assert InterviewDecision.objects.get(pk=decision.pk).note == "Asked about 9 lakh"
    assert decision.panel_present.count() == 1


def test_negotiated_salary_is_encrypted_append_only_one_chain_per_application():
    salary = NegotiatedSalaryFactory(amount_enc="750000", note_enc="includes travel")
    with connection.cursor() as cur:
        cur.execute(
            "SELECT amount_enc, note_enc FROM interviews_negotiatedsalary WHERE id = %s",
            [salary.pk],
        )
        amount_raw, note_raw = (bytes(v) for v in cur.fetchone())
    assert b"750000" not in amount_raw and b"travel" not in note_raw
    fresh = NegotiatedSalary.objects.get(pk=salary.pk)
    assert fresh.amount_enc == "750000" and fresh.note_enc == "includes travel"

    salary.basis = "per_month"
    with pytest.raises(StateNotAllowed):
        salary.save()
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("DELETE FROM interviews_negotiatedsalary WHERE id = %s", [salary.pk])

    with pytest.raises(IntegrityError), transaction.atomic():  # second root for the application
        NegotiatedSalaryFactory(application=salary.application, interview=salary.interview)
    with pytest.raises(IntegrityError), transaction.atomic():  # correction needs a reason
        NegotiatedSalaryFactory(
            application=salary.application, interview=salary.interview, supersedes=salary
        )
    NegotiatedSalaryFactory(
        application=salary.application,
        interview=salary.interview,
        supersedes=salary,
        amount_enc="800000",
        correction_reason="Typo",
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        NegotiatedSalaryFactory(basis="hourly")


# --- latest_decision / last_round_no ---


def test_latest_decision_is_the_head_of_the_chain():
    first = InterviewDecisionFactory(decision="on_hold")
    app_id = first.interview.application_id
    assert latest_decision(app_id) == first
    second = InterviewDecisionFactory(
        interview=first.interview, supersedes=first, change_reason="Reconsidered"
    )
    assert latest_decision(app_id) == second
    third = InterviewDecisionFactory(
        interview=first.interview,
        supersedes=second,
        change_reason="Final",
        decision="qualified",
    )
    assert latest_decision(app_id).pk == third.pk
    assert latest_decision(app_id, round_no=1).pk == third.pk
    assert latest_decision(app_id, round_no=2) is None


def test_latest_decision_per_round_and_none_without_decision():
    app = ApplicationFactory(stage="interview")
    assert latest_decision(app.pk) is None
    one = InterviewDecisionFactory(interview=InterviewFactory(application=app, round_no=1))
    two = InterviewDecisionFactory(
        interview=InterviewFactory(application=app, round_no=2), decision="not_qualified"
    )
    assert latest_decision(app.pk, round_no=1) == one
    assert latest_decision(app.pk, round_no=2) == two
    assert latest_decision(app.pk).pk in {one.pk, two.pk}
    # another application's decisions never leak in
    assert latest_decision(ApplicationFactory().pk) is None


def test_latest_decision_ignores_other_applications():
    mine = InterviewDecisionFactory()
    InterviewDecisionFactory()
    assert latest_decision(mine.interview.application_id) == mine


def test_last_round_no_is_the_highest_configured_round():
    job = JobPostFactory()
    assert last_round_no(job) == 1
    job.rounds = [{"no": 1, "name": "Technical"}, {"no": 3, "name": "HR"}, {"no": 2, "name": "MD"}]
    assert last_round_no(job) == 3
    job.rounds = []
    assert last_round_no(job) == 1
    job.rounds = [{"name": "broken"}]
    assert last_round_no(job) == 1


def test_batch_has_interviews_and_future_starts():
    batch = InterviewBatchFactory()
    interview = InterviewFactory(batch=batch, application__job_post=batch.job_post)
    assert list(batch.interviews.all()) == [interview]
    assert interview.starts_at > timezone.now() - dt.timedelta(minutes=1)


# --- review fixes: chains stay on one parent; round and application must agree ---


def test_a_changed_decision_must_be_for_the_same_interview():
    first = InterviewDecisionFactory()
    other_interview = InterviewFactory(application=first.interview.application, round_no=2)
    with pytest.raises(IntegrityError), transaction.atomic():
        InterviewDecisionFactory(
            interview=other_interview, supersedes=first, change_reason="wrong round"
        )


def test_decision_round_must_equal_the_interview_round():
    interview = InterviewFactory(round_no=2)
    with pytest.raises(IntegrityError), transaction.atomic():
        InterviewDecisionFactory(interview=interview, round_no=1)
    assert InterviewDecisionFactory(interview=interview).round_no == 2


def test_negotiated_salary_interview_must_belong_to_its_application():
    interview = InterviewFactory()
    stranger = ApplicationFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        NegotiatedSalaryFactory(application=stranger, interview=interview)
    NegotiatedSalaryFactory(application=interview.application, interview=interview)


def test_a_salary_correction_must_stay_on_the_same_application():
    first = NegotiatedSalaryFactory()
    other_interview = InterviewFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        NegotiatedSalaryFactory(
            application=other_interview.application,
            interview=other_interview,
            supersedes=first,
            correction_reason="mix-up",
        )
