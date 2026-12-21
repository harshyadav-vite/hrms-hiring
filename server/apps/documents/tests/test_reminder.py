"""The documents reminder: 10:00 IST, two days before the due date, once (U22 C4, H08).

Today is 03-12-2026, so every clock below is frozen in the past."""

import datetime as dt

import pytest
import time_machine

from apps.documents import common
from apps.documents.models import DocumentRequest
from apps.documents.tasks import due_reminder
from core.formatting import IST
from core.models import JobRun

pytestmark = pytest.mark.django_db

DUE = dt.date(2026, 12, 3)


def at(text: str):
    moment = dt.datetime.strptime(text, "%d-%m-%Y %H:%M").replace(tzinfo=IST)
    return time_machine.travel(moment, tick=False)


@pytest.fixture
def due_on_the_third(requested):
    DocumentRequest.objects.filter(pk=requested.doc_request.pk).update(
        due_at=common.due_at_for(DUE)
    )
    requested.doc_request.refresh_from_db()
    return requested


def reminders(mail_outbox):
    return mail_outbox.for_type("documents_reminder")


def test_it_fires_two_days_before_the_due_date_and_only_then(due_on_the_third, mail_outbox):
    for day in ("29-11-2026 10:00", "30-11-2026 10:00", "02-12-2026 10:00", "03-12-2026 10:00"):
        with at(day):
            assert due_reminder()["sent"] == 0, day
    assert reminders(mail_outbox) == []
    with at("01-12-2026 10:00"):
        counts = due_reminder()
    assert counts == {"sent": 1, "failed": 0}
    (mail,) = reminders(mail_outbox)
    assert mail.to == [due_on_the_third.w.app.candidate.email]
    assert "03 Dec 2026" in mail.body_html and "u22-token" in mail.body_html
    assert mail.dedupe_key == f"docs-reminder:{due_on_the_third.doc_request.pk}:2026-12-03"
    run = JobRun.objects.filter(name="documents.due_reminder", counts__sent=1).get()
    assert run.state == "ok"


def test_the_whole_ist_day_counts_not_just_ten_oclock(due_on_the_third, mail_outbox):
    with at("01-12-2026 00:05"):  # IST early morning: still two days before
        assert due_reminder()["sent"] == 1
    assert len(reminders(mail_outbox)) == 1


def test_an_inactive_company_gets_no_reminder(due_on_the_third, mail_outbox):
    """U61 (AS-265): reminders stop when the company is deactivated."""
    company = due_on_the_third.w.app.company
    company.status = "inactive"
    company.save(update_fields=["status"])
    with at("01-12-2026 10:00"):
        assert due_reminder()["sent"] == 0
    assert reminders(mail_outbox) == []


def test_beat_twice_sends_one_email(due_on_the_third, mail_outbox):
    with at("01-12-2026 10:00"):
        due_reminder()
        again = due_reminder()
    assert again["sent"] == 1  # it found the request again ...
    assert len(reminders(mail_outbox)) == 1  # ... but the dedupe key made it the same email
    with at("01-12-2026 10:00"):
        due_reminder()
    assert len(reminders(mail_outbox)) == 1


@pytest.mark.parametrize("state", ["submitted", "verified", "cancelled"])
def test_requests_that_are_not_with_the_candidate_get_no_reminder(
    due_on_the_third, mail_outbox, state
):
    extra = {"verified_at": dt.datetime(2026, 11, 30, tzinfo=dt.UTC)} if state == "verified" else {}
    DocumentRequest.objects.filter(pk=due_on_the_third.doc_request.pk).update(state=state, **extra)
    with at("01-12-2026 10:00"):
        assert due_reminder()["sent"] == 0
    assert reminders(mail_outbox) == []


def test_a_sent_back_request_is_reminded(due_on_the_third, mail_outbox):
    DocumentRequest.objects.filter(pk=due_on_the_third.doc_request.pk).update(state="sent_back")
    with at("01-12-2026 10:00"):
        assert due_reminder()["sent"] == 1


def test_a_closed_application_gets_no_reminder(due_on_the_third, mail_outbox):
    from apps.applications.models import Application

    Application.objects.filter(pk=due_on_the_third.w.app.pk).update(
        is_open=False, stage="withdrawn", withdrawn_at=dt.datetime(2026, 11, 30, tzinfo=dt.UTC)
    )
    with at("01-12-2026 10:00"):
        assert due_reminder()["sent"] == 0


def test_one_failing_request_does_not_stop_the_others(due_on_the_third, mail_outbox, monkeypatch):
    from apps.documents import reminders as module

    def boom(application):
        raise RuntimeError("no link")

    monkeypatch.setattr(module.common, "status_link", boom)
    with at("01-12-2026 10:00"):
        counts = due_reminder()
    assert counts == {"sent": 0, "failed": 1}
    assert JobRun.objects.get(name="documents.due_reminder").state == "ok"


def test_the_beat_entry_runs_at_ten_ist_every_day():
    from apps.documents.schedules import SCHEDULES

    (schedule,) = SCHEDULES
    assert schedule.name == "documents.due_reminder" == schedule.task
    assert schedule.crontab == "0 10 * * *" and schedule.description
