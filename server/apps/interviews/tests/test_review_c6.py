"""Review fixes (U21 C6): closed applications, postponed wording, control characters."""

from __future__ import annotations

import pytest

from apps.applications.factories import ApplicationFactory
from apps.interviews.factories import InterviewFactory
from apps.interviews.tests.conftest import BASE, iso, post, soon
from apps.interviews.textclean import strip_controls
from core.messaging.ics import IcsEvent, build_ics
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db

EVIL = "Bring ID\rATTENDEE:mailto:evil@example.test\r\nX-INJECT:1\x00\x1b\u2028end"


@pytest.fixture
def iv(w):
    return InterviewFactory(
        application=ApplicationFactory(job_post=w.job, stage="interview"),
        starts_at=soon(5),
        sender_id=w.sender.pk,
    )


def patch(client, interview, body):
    return client.patch(f"{BASE}/interviews/{interview.pk}", body, format="json")


def ics_text(message) -> str:
    return build_ics(IcsEvent.from_json(message.ics), organizer_email="hr@vdtc.co.in").decode()


def close_application(interview):
    application = interview.application
    application.stage = "rejected"
    application.stage_before_rejection = "interview"
    application.is_open = False
    application.save(update_fields=["stage", "stage_before_rejection", "is_open"])


# --- L3 -----------------------------------------------------------------------------------


def test_a_closed_application_cannot_be_rescheduled_postponed_or_answered(w, api, iv, mail_outbox):
    close_application(iv)
    client = api(w.rec)
    resp = patch(client, iv, {"startsAt": iso(soon(9)), "senderId": str(w.sender.pk)})
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert_problem(
        post(client, f"interviews/{iv.pk}/postpone", {"reason": "x"}), 409, "STATE_NOT_ALLOWED"
    )
    assert_problem(
        post(client, f"interviews/{iv.pk}/response", {"response": "confirmed"}),
        409,
        "STATE_NOT_ALLOWED",
    )
    assert mail_outbox.for_type("interview_changed") == []
    iv.refresh_from_db()
    assert iv.state == "scheduled" and iv.sequence == 0


def test_a_closed_application_can_still_have_the_interview_cancelled(w, api, iv, mail_outbox):
    close_application(iv)
    resp = post(api(w.rec), f"interviews/{iv.pk}/cancel", {"reason": "Candidate rejected"})
    assert resp.status_code == 200, resp.content
    assert len(mail_outbox.for_type("interview_changed")) == 1


# --- L4 -----------------------------------------------------------------------------------


def test_postponed_email_has_no_blank_new_date_lines(w, api, iv, mail_outbox):
    post(api(w.rec), f"interviews/{iv.pk}/postpone", {"reason": "Panel unwell"})
    [message] = mail_outbox.for_type("interview_changed")
    assert "New date" not in message.body_html and "New time" not in message.body_html
    assert "postponed" in message.body_html and "no new date yet" in message.body_html


def test_rescheduled_email_still_shows_the_new_date(w, api, iv, mail_outbox):
    patch(api(w.rec), iv, {"startsAt": iso(soon(9)), "senderId": str(w.sender.pk)})
    [message] = mail_outbox.for_type("interview_changed")
    assert "New date" in message.body_html and "New time" in message.body_html


# --- M2 -----------------------------------------------------------------------------------


def test_strip_controls():
    assert strip_controls("a\rb\tc\x00d\x1b") == "a b cd"
    assert strip_controls("a\r\nb\rc", keep_newlines=True) == "a\nb\nc"
    assert strip_controls(None) == ""


def test_control_characters_cannot_inject_ics_properties(w, api, iv, mail_outbox):
    evil = EVIL.replace("\x00", "")  # a NUL is already refused by the API (400)
    job = iv.application.job_post
    job.title = "Audit\rORGANIZER:mailto:evil@example.test"
    job.save(update_fields=["title"])
    resp = patch(
        api(w.rec),
        iv,
        {
            "startsAt": iso(soon(9)),
            "candidateNote": evil,
            "venue": evil,
            "senderId": str(w.sender.pk),
        },
    )
    assert resp.status_code == 200, resp.content
    [message] = mail_outbox.for_type("interview_changed")
    text = ics_text(message)
    lines = text.split("\r\n")
    assert not any(line.startswith(("ATTENDEE", "X-INJECT")) for line in lines)
    assert sum(1 for line in lines if line.startswith("ORGANIZER")) == 1
    assert "\x00" not in text and "\x1b" not in text and "\u2028" not in text
    assert text.count("\r") == text.count("\r\n")
    iv.refresh_from_db()
    assert "\r" not in iv.candidate_note and "\x00" not in iv.candidate_note
    assert "\r" not in iv.venue and "\x00" not in iv.venue


def test_postponed_details_in_the_seeded_company_template_have_no_blank_fields():
    from apps.messaging import placeholders

    postponed = placeholders.build_values(
        "interview_changed",
        {"change_kind": "postponed", "old_date_long": "1 Dec 2026", "old_time": "10:00 AM"},
    )["details_html"]
    assert "New date" not in postponed and "New time" not in postponed
    assert "1 Dec 2026 at 10:00 AM" in postponed and "no new date yet" in postponed
