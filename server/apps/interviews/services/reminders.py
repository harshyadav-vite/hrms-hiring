"""Reminders (H08): the evening before at 18:00 IST, and one nudge 48 hours after an unanswered
invitation. Both are safe to run twice: ``send_email`` returns the existing message for a repeated
``dedupe_key``, so a second beat run sends nothing.
"""

from __future__ import annotations

import datetime as dt

import structlog
from django.utils import timezone

from apps.interviews import emails
from apps.interviews.models import Interview
from core.formatting import IST, to_ist
from core.models import OutboundMessage

log = structlog.get_logger("hrms.interviews")

NUDGE_AFTER = dt.timedelta(hours=48)


def _qs():
    return Interview.objects.select_related(
        "application", "application__candidate", "application__job_post", "application__company"
    ).filter(state="scheduled", application__is_open=True, application__company__status="active")


def _send(interview: Interview, *, kind: str, key: str) -> str:
    """``sent``, ``already`` or ``failed`` for one interview; never raises."""
    try:
        existed = OutboundMessage.objects.filter(
            company_id=interview.application.company_id, dedupe_key=key
        ).exists()
        if existed:
            return "already"
        emails.send_reminder(interview, interview.application, kind=kind, dedupe_key=key)
        return "sent"
    except Exception:  # noqa: BLE001 - one bad row must not stop the rest
        log.error("interviews.reminder_failed", interview_id=str(interview.pk), exc_info=True)
        return "failed"


def _tally(outcomes: list[str], due: int) -> dict:
    return {
        "due": due,
        "sent": outcomes.count("sent"),
        "already": outcomes.count("already"),
        "failed": outcomes.count("failed"),
    }


def send_evening_reminders(now: dt.datetime | None = None) -> dict:
    """Every scheduled interview that starts on the next IST calendar day and was not declined."""
    now = now or timezone.now()
    tomorrow = to_ist(now).date() + dt.timedelta(days=1)
    start = dt.datetime.combine(tomorrow, dt.time.min, tzinfo=IST)
    end = start + dt.timedelta(days=1)
    rows = list(
        _qs()
        .filter(starts_at__gte=start, starts_at__lt=end)
        .exclude(candidate_response="declined")
        .order_by("starts_at", "id")
    )
    outcomes = [
        _send(
            i,
            kind="evening_before",
            key=f"reminder:{i.pk}:evening:{to_ist(i.starts_at).date().isoformat()}",
        )
        for i in rows
    ]
    return _tally(outcomes, len(rows))


def send_unconfirmed_nudges(now: dt.datetime | None = None) -> dict:
    """One nudge to each interview still Awaiting 48 hours after the invitation, still ahead."""
    now = now or timezone.now()
    rows = list(
        _qs()
        .filter(
            candidate_response="awaiting",
            invited_at__lte=now - NUDGE_AFTER,
            starts_at__gt=now,
        )
        .order_by("invited_at", "id")
    )
    outcomes = [_send(i, kind="nudge", key=f"reminder:{i.pk}:nudge") for i in rows]
    return _tally(outcomes, len(rows))
