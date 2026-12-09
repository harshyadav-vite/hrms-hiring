"""Panel decisions (U25 C3, H10 to H12)."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.documents.factories import DocumentRequestFactory
from apps.interviews.factories import InterviewDecisionFactory, InterviewFactory
from apps.interviews.kernel import latest_decision
from apps.interviews.models import Interview, InterviewDecision
from apps.interviews.tests.conftest import BASE, soon
from apps.requisitions.factories import member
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
    app = ApplicationFactory(job_post=w.job, stage="interview")
    return InterviewFactory(application=app, starts_at=soon(5), attendance="present")


def body(w, **over) -> dict:
    data = {
        "decision": "qualified",
        "score": 7.5,
        "panelPresentIds": [str(w.panel_user.pk)],
        "note": "Strong on audit procedure.",
    }
    data.update(over)
    return data


def decide(client, interview, data, **extra):
    return client.post(f"{BASE}/interviews/{interview.pk}/decision", data, format="json", **extra)


# --- recording --------------------------------------------------------------------------------


def test_panel_member_records_a_decision(w, api, iv):
    resp = decide(api(w.panel_user), iv, body(w))
    assert resp.status_code == 201, resp.content
    out = resp.json()
    assert out["decision"] == "qualified" and out["score"] == 7.5 and out["isLatest"] is True
    assert out["panelPresent"][0]["id"] == str(w.panel_user.pk)
    assert out["decidedBy"]["name"] == w.panel_user.full_name
    row = InterviewDecision.objects.get(pk=out["id"])
    assert row.score == Decimal("7.5") and row.supersedes is None and row.round_no == 1
    assert row.note == "Strong on audit procedure."
    assert_event("interviews.decision.recorded", subject=row)
    event = Event.objects.get(event_type="interviews.decision.recorded")
    assert "Strong on audit" not in str(event.payload)
    assert event.payload["application_id"] == str(iv.application_id)


def test_a_decision_moves_no_stage_even_qualified_in_the_last_round(w, api, iv):
    assert decide(api(w.panel_user), iv, body(w)).status_code == 201
    iv.application.refresh_from_db()
    assert iv.application.stage == "interview"
    assert latest_decision(iv.application_id, round_no=1).decision == "qualified"


def test_two_panel_members_can_be_present_and_the_row_keeps_both(w, api, iv):
    ids = [str(w.panel_user.pk), str(w.other_panelist.pk)]
    out = decide(api(w.panel_user), iv, body(w, panelPresentIds=ids)).json()
    assert {p["id"] for p in out["panelPresent"]} == set(ids)


@pytest.mark.parametrize("score", [0, 10, 10.0, "7.5", 7, 0.5])
def test_scores_inside_the_scale_are_accepted(w, api, iv, score):
    assert decide(api(w.panel_user), iv, body(w, score=score)).status_code == 201


# --- validation -------------------------------------------------------------------------------


def test_decision_is_required_and_must_be_known(w, api, iv):
    client = api(w.panel_user)
    for value in (None, "", "maybe"):
        resp = decide(client, iv, body(w, decision=value))
        assert_problem(resp, 400, "VALIDATION_ERROR")
        assert "decision" in resp.json()["fieldErrors"]
    assert not InterviewDecision.objects.exists()


@pytest.mark.parametrize("score", [None, "", "  "])
def test_score_is_required_for_every_decision(w, api, iv, score):
    for decision in ("qualified", "not_qualified", "on_hold"):
        resp = decide(api(w.panel_user), iv, body(w, decision=decision, score=score))
        assert_problem(resp, 400, "SCORE_REQUIRED")
        assert "score" in resp.json()["fieldErrors"]
    data = body(w)
    del data["score"]
    assert_problem(decide(api(w.panel_user), iv, data), 400, "SCORE_REQUIRED")


@pytest.mark.parametrize("score", [10.5, 11, -1, 7.55, "abc", "NaN", True, 100])
def test_score_must_be_on_the_scale_with_one_decimal(w, api, iv, score):
    resp = decide(api(w.panel_user), iv, body(w, score=score))
    assert resp.status_code == 400, (score, resp.content)
    assert resp.json()["code"] in {"VALIDATION_ERROR", "SCORE_REQUIRED"}
    assert not InterviewDecision.objects.exists()


def test_the_scale_follows_the_jobs_score_max(w, api, iv):
    w.job.score_max = Decimal("5.0")
    w.job.save()
    assert_problem(decide(api(w.panel_user), iv, body(w, score=7.5)), 400, "VALIDATION_ERROR")
    assert decide(api(w.panel_user), iv, body(w, score=4.5)).status_code == 201


def test_panel_present_rules(w, api, iv):
    client = api(w.panel_user)
    empty = decide(client, iv, body(w, panelPresentIds=[]))
    assert_problem(empty, 400, "VALIDATION_ERROR")
    assert "panelPresentIds" in empty.json()["fieldErrors"]
    # someone who is not on the job's panel
    outsider_on_company = member(w.company, ["panel_member"])
    bad = decide(
        client, iv, body(w, panelPresentIds=[str(w.panel_user.pk), str(outsider_on_company.pk)])
    )
    assert_problem(bad, 400, "VALIDATION_ERROR")
    # the recorder must be ticked (H12)
    missing = decide(client, iv, body(w, panelPresentIds=[str(w.other_panelist.pk)]))
    assert_problem(missing, 400, "VALIDATION_ERROR")
    unknown = decide(client, iv, body(w, panelPresentIds=[str(uuid.uuid4()), str(w.panel_user.pk)]))
    assert_problem(unknown, 400, "VALIDATION_ERROR")
    assert not InterviewDecision.objects.exists()


# --- changes, runs twice ----------------------------------------------------------------------


def test_same_idempotency_key_replays_and_a_second_identical_submit_is_409(w, api, iv):
    client = api(w.panel_user)
    first = decide(client, iv, body(w), HTTP_IDEMPOTENCY_KEY="u25-decision-key")
    again = decide(client, iv, body(w), HTTP_IDEMPOTENCY_KEY="u25-decision-key")
    assert first.status_code == 201 and again.status_code == 201
    assert again["Idempotent-Replay"] == "true"
    assert again.json()["id"] == first.json()["id"]
    # a distinct submit of the very same values: refused, one row
    assert_problem(decide(client, iv, body(w)), 409, "CONFLICT")
    assert InterviewDecision.objects.count() == 1
    assert_event("interviews.decision.recorded", count=1)


def test_a_change_needs_a_reason_and_appends_a_row_the_latest_counts(w, api, iv):
    client = api(w.panel_user)
    first = decide(client, iv, body(w)).json()
    no_reason = decide(client, iv, body(w, decision="not_qualified", score=4))
    assert_problem(no_reason, 400, "VALIDATION_ERROR")
    assert "changeReason" in no_reason.json()["fieldErrors"]
    changed = decide(
        client, iv, body(w, decision="not_qualified", score=4, changeReason="Failed the case study")
    )
    assert changed.status_code == 201, changed.content
    out = changed.json()
    assert out["supersedesId"] == first["id"] and out["changeReason"] == "Failed the case study"
    assert InterviewDecision.objects.count() == 2
    latest = latest_decision(iv.application_id)
    assert str(latest.pk) == out["id"] and latest.decision == "not_qualified"
    event = Event.objects.filter(event_type="interviews.decision.recorded").order_by("occurred_at")[
        1
    ]
    assert event.payload["before"]["decision"] == "qualified"
    assert event.payload["after"]["decision"] == "not_qualified"
    # an identical repeat of the change is refused
    again = decide(
        client, iv, body(w, decision="not_qualified", score=4, changeReason="Failed the case study")
    )
    assert_problem(again, 409, "CONFLICT")
    assert InterviewDecision.objects.count() == 2


def test_another_panel_member_can_change_it_with_a_reason(w, api, iv):
    decide(api(w.panel_user), iv, body(w))
    resp = decide(
        api(w.other_panelist),
        iv,
        body(w, panelPresentIds=[str(w.other_panelist.pk)], score=6, changeReason="Panel agreed"),
    )
    assert resp.status_code == 201
    assert latest_decision(iv.application_id).decided_by == w.other_panelist


def test_latest_decision_per_round_and_newest_overall(w):
    app = ApplicationFactory(job_post=w.job, stage="interview")
    one = InterviewFactory(application=app, round_no=1, starts_at=soon(5))
    two = InterviewFactory(application=app, round_no=2, starts_at=soon(6))
    first = InterviewDecisionFactory(interview=one, decision="qualified")
    second = InterviewDecisionFactory(interview=two, decision="on_hold")
    assert latest_decision(app.pk, round_no=1).pk == first.pk
    assert latest_decision(app.pk, round_no=2).pk == second.pk
    assert latest_decision(app.pk).pk == second.pk
    changed = InterviewDecisionFactory(
        interview=one, decision="not_qualified", supersedes=first, change_reason="Reconsidered"
    )
    assert latest_decision(app.pk, round_no=1).pk == changed.pk


# --- the documents lock, states ---------------------------------------------------------------


@pytest.mark.parametrize("state", ["sent", "submitted", "sent_back", "verified"])
def test_a_documents_request_locks_decisions(w, api, iv, state):
    extra = {"verified_at": timezone.now()} if state == "verified" else {}
    DocumentRequestFactory(application=iv.application, state=state, **extra)
    resp = decide(api(w.panel_user), iv, body(w))
    assert_problem(resp, 409, "DECISION_LOCKED")
    assert not InterviewDecision.objects.exists()


def test_a_change_after_documents_were_requested_is_locked_until_cancelled(w, api, iv):
    client = api(w.panel_user)
    assert decide(client, iv, body(w)).status_code == 201
    request = DocumentRequestFactory(application=iv.application, state="sent")
    change = body(w, score=5, changeReason="Rethink")
    assert_problem(decide(client, iv, change), 409, "DECISION_LOCKED")
    type(request).objects.filter(pk=request.pk).update(state="cancelled")
    assert decide(client, iv, change).status_code == 201


@pytest.mark.parametrize("state", ["cancelled", "postponed"])
def test_only_scheduled_or_completed_interviews_take_a_decision(w, api, iv, state):
    # another live interview keeps the application visible to the panel
    InterviewFactory(application=iv.application, round_no=2, starts_at=soon(6))
    Interview.objects.filter(pk=iv.pk).update(state=state)
    assert_problem(decide(api(w.panel_user), iv, body(w)), 409, "STATE_NOT_ALLOWED")


def test_a_completed_interview_takes_a_decision(w, api, iv):
    Interview.objects.filter(pk=iv.pk).update(state="completed")
    assert decide(api(w.panel_user), iv, body(w)).status_code == 201


def test_a_closed_application_takes_no_decision(w, api):
    closed = InterviewFactory(
        application=ApplicationFactory(job_post=w.job, stage="withdrawn"), starts_at=soon(5)
    )
    assert_problem(decide(api(w.panel_user), closed, body(w)), 409, "STATE_NOT_ALLOWED")


# --- permissions ------------------------------------------------------------------------------


def test_decision_permissions(w, iv, api, outsider):
    url = f"{BASE}/interviews/{iv.pk}/decision"
    assert_permission_matrix(
        url,
        "post",
        allowed=[w.panel_user, w.other_panelist],
        denied=[w.hr, w.rec, w.hm, w.nobody],
        data_factory=lambda user: body(w),
    )
    assert_other_company_denied(api(outsider), "post", url, body(w))


def test_a_hiring_manager_who_is_not_on_the_panel_is_403_and_nothing_is_written(w, api, iv):
    assert_problem(decide(api(w.hm), iv, body(w, panelPresentIds=[str(w.hm.pk)])), 403, "FORBIDDEN")
    assert not InterviewDecision.objects.exists()


def test_a_panel_member_of_another_job_gets_404(w, api, iv):
    stranger = member(w.company, ["panel_member"])
    w.j2.panel.add(stranger)
    resp = decide(api(stranger), iv, body(w, panelPresentIds=[str(stranger.pk)]))
    assert_problem(resp, 404, "NOT_FOUND")


def test_a_hiring_manager_on_another_jobs_panel_cannot_decide_here(w, api, iv):
    w.j2.panel.add(w.hm)  # panel keys apply to j2 only, never to w.job
    resp = decide(api(w.hm), iv, body(w, panelPresentIds=[str(w.hm.pk)]))
    assert resp.status_code in (403, 404)
    assert not InterviewDecision.objects.exists()


def test_the_decision_is_not_in_any_public_status_payload(w, iv):
    from apps.interviews import selectors

    InterviewDecisionFactory(interview=iv, note="private words")
    section = selectors.public_interviews_section(iv.application)
    assert "private words" not in str(section) and "decision" not in str(section).lower()


# --- L4 attendance gate (H07) -----------------------------------------------------------------


def test_an_unmarked_attendance_blocks_qualified_and_not_qualified(w, api, iv):
    Interview.objects.filter(pk=iv.pk).update(attendance=None)
    for choice in ("qualified", "not_qualified"):
        resp = decide(api(w.panel_user), iv, body(w, decision=choice))
        assert_problem(resp, 409, "ATTENDANCE_NOT_MARKED")
    assert not InterviewDecision.objects.exists()


def test_a_no_show_can_only_be_put_on_hold(w, api, iv):
    Interview.objects.filter(pk=iv.pk).update(attendance="absent")
    for choice in ("qualified", "not_qualified"):
        resp = decide(api(w.panel_user), iv, body(w, decision=choice))
        assert_problem(resp, 409, "CANDIDATE_ABSENT")
    assert not InterviewDecision.objects.exists()
    assert decide(api(w.panel_user), iv, body(w, decision="on_hold")).status_code == 201


def test_a_no_show_cannot_pass_the_last_round_gate(w, api, iv):
    """What U22 reads (``latest_decision`` in the last round) can never be Qualified for a no-show."""
    from apps.interviews.kernel import last_round_no

    Interview.objects.filter(pk=iv.pk).update(attendance="absent", round_no=last_round_no(w.job))
    decide(api(w.panel_user), iv, body(w, decision="qualified"))
    latest = latest_decision(iv.application_id, round_no=last_round_no(w.job))
    assert latest is None or latest.decision != "qualified"


# --- L5 only active panel members -------------------------------------------------------------


def test_a_deactivated_panel_member_cannot_be_ticked_present(w, api, iv):
    w.other_panelist.status = "inactive"
    w.other_panelist.save(update_fields=["status"])
    resp = decide(
        api(w.panel_user),
        iv,
        body(w, panelPresentIds=[str(w.panel_user.pk), str(w.other_panelist.pk)]),
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "panelPresentIds" in resp.json()["fieldErrors"]
