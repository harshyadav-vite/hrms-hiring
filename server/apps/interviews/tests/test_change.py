"""Reschedule, postpone, cancel and the answer set by hand (U21 C2)."""

from __future__ import annotations

import datetime as dt

import pytest
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.interviews.factories import InterviewFactory
from apps.interviews.models import Interview
from apps.interviews.tests.conftest import BASE, iso, post, soon
from apps.jobs.factories import JobPostFactory
from core.messaging.ics import IcsEvent, build_ics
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
    """A scheduled round-1 interview the candidate has already confirmed."""
    application = ApplicationFactory(job_post=w.job, stage="interview")
    return InterviewFactory(
        application=application,
        starts_at=soon(5),
        sender_id=w.sender.pk,
        candidate_response="confirmed",
        responded_at=timezone.now(),
        response_source="candidate",
    )


def patch(client, interview, body):
    return client.patch(f"{BASE}/interviews/{interview.pk}", body, format="json")


def ics_text(message) -> str:
    return build_ics(IcsEvent.from_json(message.ics), organizer_email="hr@vdtc.co.in").decode()


# --- reschedule ---------------------------------------------------------------------------


def test_reschedule_resets_the_answer_bumps_sequence_and_emails(w, api, iv, mail_outbox):
    new_start = soon(8, hour=6)
    resp = patch(
        api(w.rec),
        iv,
        {"startsAt": iso(new_start), "venue": "Branch office", "senderId": str(w.sender.pk)},
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["response"] == "awaiting" and body["venue"] == "Branch office"
    assert body["responseSource"] is None and body["respondedAt"] is None
    iv.refresh_from_db()
    assert iv.starts_at == new_start and iv.sequence == 1 and iv.candidate_response == "awaiting"
    assert iv.responded_at is None and iv.response_source is None
    [message] = mail_outbox.for_type("interview_changed")
    assert message.application_id == iv.application_id and "rescheduled" in message.body_html
    text = ics_text(message)
    assert "METHOD:REQUEST" in text and "SEQUENCE:1" in text and f"UID:{iv.pk}@hrms" in text
    assert "Branch office" in text
    assert_event("interviews.interview.rescheduled", subject=iv)
    payload = Event.objects.get(event_type="interviews.interview.rescheduled").payload
    assert payload["before"]["venue"] == "Head office, 3rd floor"
    assert payload["after"]["venue"] == "Branch office"


def test_reschedule_only_the_place_also_resets_the_answer(w, api, iv):
    resp = patch(api(w.rec), iv, {"mode": "virtual", "meetingUrl": "https://meet.example.test/z"})
    assert resp.status_code == 200, resp.content
    iv.refresh_from_db()
    assert iv.mode == "virtual" and iv.venue == "" and iv.candidate_response == "awaiting"


def test_reschedule_with_nothing_changed_is_refused(w, api, iv, mail_outbox):
    resp = patch(api(w.rec), iv, {"startsAt": iso(iv.starts_at)})
    assert_problem(resp, 400, "VALIDATION_ERROR")
    iv.refresh_from_db()
    assert iv.sequence == 0 and iv.candidate_response == "confirmed"
    assert len(mail_outbox) == 0


def test_reschedule_into_the_past_is_refused(w, api, iv):
    resp = patch(api(w.rec), iv, {"startsAt": "2020-01-01T10:00:00Z"})
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_reschedule_checks_the_optimistic_lock(w, api, iv):
    stale = iso(iv.updated_at - dt.timedelta(minutes=5))
    resp = patch(api(w.rec), iv, {"startsAt": iso(soon(9)), "expectedUpdatedAt": stale})
    assert_problem(resp, 409, "STALE_WRITE")
    iv.refresh_from_db()
    assert iv.sequence == 0


def test_reschedule_with_the_current_version_passes(w, api, iv):
    resp = patch(
        api(w.rec), iv, {"startsAt": iso(soon(9)), "expectedUpdatedAt": iso(iv.updated_at)}
    )
    assert resp.status_code == 200, resp.content


def test_reschedule_of_a_cancelled_interview_is_refused(w, api, iv, mail_outbox):
    post(api(w.rec), f"interviews/{iv.pk}/cancel", {"reason": "Role on hold"})
    before = len(mail_outbox)
    resp = patch(api(w.rec), iv, {"startsAt": iso(soon(9))})
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert len(mail_outbox) == before


def test_two_changes_give_sequence_two(w, api, iv):
    client = api(w.rec)
    patch(client, iv, {"startsAt": iso(soon(8))})
    patch(client, iv, {"startsAt": iso(soon(9))})
    iv.refresh_from_db()
    assert iv.sequence == 2


# --- postpone -----------------------------------------------------------------------------


def test_postpone_resets_the_answer_and_withdraws_the_calendar_entry(w, api, iv, mail_outbox):
    resp = post(
        api(w.rec),
        f"interviews/{iv.pk}/postpone",
        {"reason": "Panel member unwell", "senderId": str(w.sender.pk)},
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["state"] == "postponed" and resp.json()["response"] == "awaiting"
    iv.refresh_from_db()
    assert iv.sequence == 1 and iv.state == "postponed"
    [message] = mail_outbox.for_type("interview_changed")
    assert "postponed" in message.body_html
    text = ics_text(message)
    assert "METHOD:CANCEL" in text and "STATUS:CANCELLED" in text and "SEQUENCE:1" in text
    event = Event.objects.get(event_type="interviews.interview.postponed")
    assert event.payload["reason"] == "Panel member unwell"


def test_postpone_twice_is_refused_and_sends_once(w, api, iv, mail_outbox):
    client = api(w.rec)
    first = post(client, f"interviews/{iv.pk}/postpone", {"reason": "Unwell"})
    second = post(client, f"interviews/{iv.pk}/postpone", {"reason": "Unwell"})
    assert first.status_code == 200
    assert_problem(second, 409, "STATE_NOT_ALLOWED")
    assert len(mail_outbox.for_type("interview_changed")) == 1
    iv.refresh_from_db()
    assert iv.sequence == 1


def test_postpone_needs_a_reason(w, api, iv):
    assert_problem(post(api(w.rec), f"interviews/{iv.pk}/postpone", {}), 400, "VALIDATION_ERROR")
    assert_problem(
        post(api(w.rec), f"interviews/{iv.pk}/postpone", {"reason": "  "}), 400, "VALIDATION_ERROR"
    )


def test_a_postponed_interview_is_rescheduled_with_a_new_time(w, api, iv, mail_outbox):
    client = api(w.rec)
    post(client, f"interviews/{iv.pk}/postpone", {"reason": "Unwell"})
    assert_problem(patch(client, iv, {"venue": "Elsewhere"}), 400, "VALIDATION_ERROR")
    resp = patch(client, iv, {"startsAt": iso(soon(12))})
    assert resp.status_code == 200, resp.content
    assert resp.json()["state"] == "scheduled"
    iv.refresh_from_db()
    assert iv.sequence == 2
    last = mail_outbox.for_type("interview_changed")[-1]
    text = ics_text(last)
    assert "METHOD:REQUEST" in text and "SEQUENCE:2" in text and f"UID:{iv.pk}@hrms" in text


# --- cancel -------------------------------------------------------------------------------


def test_cancel_sends_a_cancelled_ics_and_keeps_the_application_in_interview(
    w, api, iv, mail_outbox
):
    resp = post(api(w.rec), f"interviews/{iv.pk}/cancel", {"reason": "Role on hold"})
    assert resp.status_code == 200, resp.content
    assert resp.json()["state"] == "cancelled"
    iv.refresh_from_db()
    assert iv.state == "cancelled" and iv.sequence == 1
    iv.application.refresh_from_db()
    assert iv.application.stage == "interview"
    [message] = mail_outbox.for_type("interview_changed")
    assert "cancelled" in message.body_html
    text = ics_text(message)
    assert "METHOD:CANCEL" in text and "STATUS:CANCELLED" in text
    assert f"UID:{iv.pk}@hrms" in text and "TZID:Asia/Kolkata" in text
    assert_event("interviews.interview.cancelled", subject=iv)


def test_cancel_twice_is_refused_and_sends_once(w, api, iv, mail_outbox):
    client = api(w.rec)
    first = post(client, f"interviews/{iv.pk}/cancel", {"reason": "Role on hold"})
    second = post(client, f"interviews/{iv.pk}/cancel", {"reason": "Role on hold"})
    assert first.status_code == 200
    assert_problem(second, 409, "STATE_NOT_ALLOWED")
    assert len(mail_outbox.for_type("interview_changed")) == 1


def test_cancel_with_the_same_key_replays(w, api, iv, mail_outbox):
    client = api(w.rec)
    body = {"reason": "Role on hold"}
    a = post(client, f"interviews/{iv.pk}/cancel", body, HTTP_IDEMPOTENCY_KEY="u21-cancel-01")
    b = post(client, f"interviews/{iv.pk}/cancel", body, HTTP_IDEMPOTENCY_KEY="u21-cancel-01")
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    assert len(mail_outbox.for_type("interview_changed")) == 1


def test_change_emails_copy_company_addresses_only(w, api, iv, mail_outbox):
    bad = post(
        api(w.rec),
        f"interviews/{iv.pk}/cancel",
        {"reason": "Role on hold", "cc": ["x@gmail.com"]},
    )
    assert_problem(bad, 400, "CC_DOMAIN_NOT_ALLOWED")
    iv.refresh_from_db()
    assert iv.state == "scheduled" and len(mail_outbox) == 0


# --- answer by hand -----------------------------------------------------------------------


def test_staff_sets_the_answer_by_hand(w, api, iv):
    iv.candidate_response = "awaiting"
    iv.responded_at = None
    iv.response_source = None
    iv.save()
    resp = post(api(w.rec), f"interviews/{iv.pk}/response", {"response": "confirmed"})
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["response"] == "confirmed" and body["responseSource"] == "staff"
    assert body["respondedAt"]
    assert_event("interviews.interview.response_set", subject=iv)


def test_staff_decline_needs_a_reason_and_flags_the_row(w, api, iv):
    client = api(w.rec)
    assert_problem(
        post(client, f"interviews/{iv.pk}/response", {"response": "declined"}),
        400,
        "VALIDATION_ERROR",
    )
    resp = post(
        client, f"interviews/{iv.pk}/response", {"response": "declined", "reason": "Got a job"}
    )
    assert resp.status_code == 200
    assert resp.json()["flagged"] is True and resp.json()["responseReason"] == "Got a job"


def test_staff_can_change_a_candidate_answer(w, api, iv):
    resp = post(
        api(w.rec),
        f"interviews/{iv.pk}/response",
        {"response": "declined", "reason": "Phoned to say no"},
    )
    assert resp.status_code == 200
    iv.refresh_from_db()
    assert iv.candidate_response == "declined" and iv.response_source == "staff"


def test_same_answer_again_changes_nothing(w, api, iv):
    client = api(w.rec)
    post(client, f"interviews/{iv.pk}/response", {"response": "declined", "reason": "No"})
    count = Event.objects.filter(event_type="interviews.interview.response_set").count()
    again = post(client, f"interviews/{iv.pk}/response", {"response": "declined", "reason": "No"})
    assert again.status_code == 200
    assert Event.objects.filter(event_type="interviews.interview.response_set").count() == count


@pytest.mark.parametrize("state", ["cancelled", "postponed", "completed"])
def test_answer_by_hand_only_while_scheduled(w, api, iv, state):
    iv.state = state
    iv.save()
    resp = post(api(w.rec), f"interviews/{iv.pk}/response", {"response": "confirmed"})
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")


# --- access -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "method", "body"),
    [
        ("", "patch", {"startsAt": "2030-01-01T05:00:00Z"}),
        ("/postpone", "post", {"reason": "x"}),
        ("/cancel", "post", {"reason": "x"}),
        ("/response", "post", {"response": "confirmed"}),
    ],
)
def test_change_permissions(w, iv, api, outsider, path, method, body):
    url = f"{BASE}/interviews/{iv.pk}{path}"
    assert_permission_matrix(
        url,
        method,
        allowed=[w.hr, w.rec],
        denied=[w.hm, w.panel_user, w.nobody],
        data_factory=lambda user: {"reason": "", **body} if method == "post" else {"venue": ""},
    )
    assert_other_company_denied(api(outsider), method, url, body)


def test_another_companys_interview_is_404(w, api, other_company):
    foreign = InterviewFactory(
        application=ApplicationFactory(
            job_post=JobPostFactory(company=other_company, state="published"), stage="interview"
        )
    )
    client = api(w.hr)
    assert_problem(patch(client, foreign, {"venue": "x"}), 404, "NOT_FOUND")
    for tail, body in (
        ("cancel", {"reason": "x"}),
        ("postpone", {"reason": "x"}),
        ("response", {"response": "confirmed"}),
    ):
        assert_problem(post(client, f"interviews/{foreign.pk}/{tail}", body), 404, "NOT_FOUND")
    assert Interview.objects.get(pk=foreign.pk).state == "scheduled"


# --- reason lists (U54): 400 instead of a silent cut, reason_source in the event ---------------


def _option(company, category, label):
    from apps.masters.models import ReasonOption

    return ReasonOption.objects.create(company=company, category=category, label=label)


@pytest.mark.parametrize("path", ["postpone", "cancel"])
def test_an_over_long_reason_is_a_400_and_changes_nothing(w, api, iv, path, mail_outbox):
    resp = post(api(w.rec), f"interviews/{iv.pk}/{path}", {"reason": "x" * 501})
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "reason" in body["fieldErrors"]
    iv.refresh_from_db()
    assert iv.state == "scheduled" and not mail_outbox.for_type("interview_changed")
    ok = post(api(w.rec), f"interviews/{iv.pk}/{path}", {"reason": "x" * 500})
    assert ok.status_code == 200, ok.content


def test_staff_response_over_500_is_a_400(w, api, iv):
    resp = post(
        api(w.rec), f"interviews/{iv.pk}/response", {"response": "declined", "reason": "y" * 501}
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")
    iv.refresh_from_db()
    assert iv.candidate_response == "confirmed"


def test_cancel_postpone_and_response_events_carry_reason_source(w, api, iv, company):
    _option(company, "interview_cancel", "Role on hold")
    _option(company, "interview_cant_attend", "Unwell")
    client = api(w.rec)
    post(client, f"interviews/{iv.pk}/response", {"response": "declined", "reason": "unwell"})
    post(client, f"interviews/{iv.pk}/cancel", {"reason": "Role on hold"})
    assert (
        Event.objects.get(event_type="interviews.interview.response_set").payload["reason_source"]
        == "list"
    )
    assert (
        Event.objects.get(event_type="interviews.interview.cancelled").payload["reason_source"]
        == "list"
    )


def test_postpone_with_own_words_is_other(w, api, iv, company):
    _option(company, "interview_postpone", "Panel unavailable")
    post(api(w.rec), f"interviews/{iv.pk}/postpone", {"reason": "Fire drill"})
    event = Event.objects.get(event_type="interviews.interview.postponed")
    assert event.payload["reason_source"] == "other"


def test_a_confirmed_response_has_no_reason_source_key(w, api, iv):
    client = api(w.rec)
    post(client, f"interviews/{iv.pk}/response", {"response": "declined", "reason": "Unwell"})
    post(client, f"interviews/{iv.pk}/response", {"response": "confirmed"})
    last = Event.objects.filter(event_type="interviews.interview.response_set").latest(
        "occurred_at"
    )
    assert last.payload["after"]["candidate_response"] == "confirmed"
    assert "reason_source" not in last.payload
