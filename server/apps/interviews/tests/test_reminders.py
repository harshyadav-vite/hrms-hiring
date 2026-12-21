"""Reminders (H08): the evening before at 18:00 IST and one nudge after 48 hours (U21 C4).

The clock only ever moves into the PAST (HANDOFF-W1); every date below is before today.
"""

from __future__ import annotations

import datetime as dt

import pytest

from apps.applications.factories import ApplicationFactory
from apps.interviews import tasks
from apps.interviews.factories import InterviewFactory
from apps.interviews.models import Interview
from apps.interviews.schedules import SCHEDULES
from core.formatting import IST
from core.jobs import JobRun

pytestmark = pytest.mark.django_db


def ist(text: str) -> dt.datetime:
    return dt.datetime.strptime(text, "%d-%m-%Y %H:%M").replace(tzinfo=IST)


@pytest.fixture
def make(w):
    def build(starts: str, **over) -> Interview:
        application = ApplicationFactory(job_post=w.job, stage="interview")
        over.setdefault("sender_id", w.sender.pk)
        over.setdefault("invited_at", ist("20-11-2026 09:00"))
        if over.get("candidate_response", "awaiting") != "awaiting":
            over.setdefault("responded_at", ist("21-11-2026 09:00"))
            over.setdefault("response_source", "candidate")
            if over["candidate_response"] == "declined":
                over.setdefault("response_reason", "Unavailable")
        return InterviewFactory(application=application, starts_at=ist(starts), **over)

    return build


def keys(mail_outbox) -> list[str]:
    return sorted(m.dedupe_key for m in mail_outbox.for_type("interview_reminder"))


# --- schedule entries -----------------------------------------------------------------------


def test_the_two_beat_entries_are_declared():
    by_name = {s.name: s for s in SCHEDULES}
    assert by_name["interviews.evening_reminder"].crontab == "0 18 * * *"
    assert by_name["interviews.unconfirmed_nudge"].crontab == "0 * * * *"
    assert tasks.evening_reminder.name == "interviews.evening_reminder"
    assert tasks.unconfirmed_nudge.name == "interviews.unconfirmed_nudge"


# --- evening before ------------------------------------------------------------------------


def test_evening_reminder_goes_to_tomorrows_scheduled_interviews_only(
    w, make, mail_outbox, freeze_ist
):
    tomorrow = make("01-12-2026 10:00")
    tomorrow_late = make("01-12-2026 23:30")  # still tomorrow in IST (18:00 UTC)
    confirmed = make("01-12-2026 11:00", candidate_response="confirmed")
    make("01-12-2026 12:00", candidate_response="declined")
    make("01-12-2026 12:30", state="cancelled")
    make("01-12-2026 12:45", state="postponed")
    make("30-11-2026 20:00")  # today
    make("02-12-2026 10:00")  # the day after tomorrow
    freeze_ist("30-11-2026 18:00")
    out = tasks.evening_reminder()
    assert out == {"due": 3, "sent": 3, "already": 0, "failed": 0}
    assert keys(mail_outbox) == sorted(
        f"reminder:{i.pk}:evening:2026-12-01" for i in (tomorrow, tomorrow_late, confirmed)
    )
    sent = {m.application_id: m for m in mail_outbox.for_type("interview_reminder")}
    message = sent[tomorrow.application_id]
    assert message.to == [tomorrow.application.candidate.email]
    assert "01 Dec 2026" in message.body_html and "10:00 AM" in message.body_html


def test_evening_reminder_runs_twice_sends_once(w, make, mail_outbox, freeze_ist):
    make("01-12-2026 10:00")
    freeze_ist("30-11-2026 18:00")
    first = tasks.evening_reminder()
    second = tasks.evening_reminder()
    assert first["sent"] == 1 and second == {"due": 1, "sent": 0, "already": 1, "failed": 0}
    assert len(mail_outbox.for_type("interview_reminder")) == 1


def test_evening_reminder_skips_a_closed_application(w, make, mail_outbox, freeze_ist):
    row = make("01-12-2026 10:00")
    row.application.stage = "rejected"
    row.application.stage_before_rejection = "interview"
    row.application.is_open = False
    row.application.save(update_fields=["stage", "stage_before_rejection", "is_open"])
    freeze_ist("30-11-2026 18:00")
    assert tasks.evening_reminder()["due"] == 0
    assert mail_outbox.for_type("interview_reminder") == []


def test_reminders_skip_an_inactive_company(w, company, make, mail_outbox, freeze_ist):
    """U61 (AS-265): a deactivated company's candidates and staff get nothing from the jobs."""
    make("01-12-2026 10:00")
    make("25-11-2026 10:00")  # past the nudge threshold too
    company.status = "inactive"
    company.save(update_fields=["status"])
    freeze_ist("30-11-2026 18:00")
    assert tasks.evening_reminder()["due"] == 0
    assert tasks.unconfirmed_nudge()["due"] == 0
    assert mail_outbox.for_type("interview_reminder") == []


def test_a_rescheduled_interview_gets_a_new_reminder_for_its_new_day(
    w, make, mail_outbox, freeze_ist
):
    row = make("01-12-2026 10:00")
    freeze_ist("30-11-2026 18:00")
    tasks.evening_reminder()
    row.starts_at = ist("02-12-2026 10:00")
    row.save(update_fields=["starts_at"])
    freeze_ist("01-12-2026 18:00")
    out = tasks.evening_reminder()
    assert out["sent"] == 1
    assert keys(mail_outbox) == [
        f"reminder:{row.pk}:evening:2026-12-01",
        f"reminder:{row.pk}:evening:2026-12-02",
    ]


def test_evening_reminder_writes_a_job_run(w, make, freeze_ist):
    make("01-12-2026 10:00")
    freeze_ist("30-11-2026 18:00")
    tasks.evening_reminder()
    run = JobRun.objects.get(name="interviews.evening_reminder")
    assert run.state == "ok" and run.counts["sent"] == 1


def test_one_failing_row_does_not_stop_the_others(w, make, mail_outbox, freeze_ist, monkeypatch):
    bad = make("01-12-2026 10:00")
    make("01-12-2026 11:00")
    freeze_ist("30-11-2026 18:00")
    from apps.interviews import emails

    real = emails.send_reminder

    def flaky(interview, application, **kw):
        if interview.pk == bad.pk:
            raise RuntimeError("boom")
        return real(interview, application, **kw)

    monkeypatch.setattr(emails, "send_reminder", flaky)
    out = tasks.evening_reminder()
    assert out["sent"] == 1 and out["failed"] == 1


# --- 48 h nudge ----------------------------------------------------------------------------


def test_nudge_goes_once_to_unanswered_interviews_at_48_hours(w, make, mail_outbox, freeze_ist):
    first = make("05-12-2026 10:00", invited_at=ist("28-11-2026 10:00"))
    second = make("05-12-2026 11:00", invited_at=ist("28-11-2026 11:00"))
    freeze_ist("30-11-2026 09:59")  # 47 h 59 min after the first
    assert tasks.unconfirmed_nudge()["due"] == 0
    freeze_ist("30-11-2026 10:00")  # exactly 48 h
    assert tasks.unconfirmed_nudge() == {"due": 1, "sent": 1, "already": 0, "failed": 0}
    assert keys(mail_outbox) == [f"reminder:{first.pk}:nudge"]
    freeze_ist("30-11-2026 11:00")  # the next hourly run: the first is not nudged again
    assert tasks.unconfirmed_nudge() == {"due": 2, "sent": 1, "already": 1, "failed": 0}
    freeze_ist("01-12-2026 12:00")
    assert tasks.unconfirmed_nudge()["sent"] == 0
    assert keys(mail_outbox) == sorted(
        [f"reminder:{first.pk}:nudge", f"reminder:{second.pk}:nudge"]
    )


def test_nudge_is_skipped_for_confirmed_declined_cancelled_postponed_and_past(
    w, make, mail_outbox, freeze_ist
):
    old = ist("20-11-2026 10:00")
    make("05-12-2026 10:00", invited_at=old, candidate_response="confirmed")
    make("05-12-2026 10:30", invited_at=old, candidate_response="declined")
    make("05-12-2026 11:00", invited_at=old, state="cancelled")
    make("05-12-2026 11:30", invited_at=old, state="postponed")
    make("25-11-2026 10:00", invited_at=old)  # already in the past
    make("05-12-2026 12:00", invited_at=None)  # never invited
    freeze_ist("30-11-2026 10:00")
    out = tasks.unconfirmed_nudge()
    assert out["due"] == 0
    assert mail_outbox.for_type("interview_reminder") == []


def test_nudge_writes_a_job_run(w, make, freeze_ist):
    make("05-12-2026 10:00", invited_at=ist("20-11-2026 10:00"))
    freeze_ist("30-11-2026 10:00")
    tasks.unconfirmed_nudge()
    run = JobRun.objects.get(name="interviews.unconfirmed_nudge")
    assert run.state == "ok" and run.counts["sent"] == 1
