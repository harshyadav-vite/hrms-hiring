"""Checks shared by the scheduling services (U21)."""

from __future__ import annotations

import datetime as dt

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from django.utils import timezone

from apps.applications.models import CUSTOM_PREFIX
from apps.interviews.models import Interview
from apps.interviews.textclean import strip_controls
from core.errors import Conflict, ValidationFailed

MAX_NOTE = 1000

_URL = URLValidator(schemes=["https"])


def refused(detail: str) -> Conflict:
    return Conflict(detail, code="STAGE_TRANSITION_NOT_ALLOWED")


def clean_place(mode: str, venue: str, meeting_url: str) -> tuple[str, str]:
    """H03: in person needs a venue; virtual needs a typed ``https://`` meeting link. Only the part
    that belongs to the mode is kept."""
    venue = " ".join(strip_controls(venue).split())
    meeting_url = (meeting_url or "").strip()
    if mode == "in_person":
        if not venue:
            raise ValidationFailed(
                "Enter the venue.", field_errors={"venue": ["The venue is required."]}
            )
        return venue[:300], ""
    if mode == "virtual":
        message = "Enter the meeting link, starting with https://"
        if not meeting_url:
            raise ValidationFailed(message, field_errors={"meetingUrl": [message]})
        try:
            _URL(meeting_url)
        except DjangoValidationError:
            raise ValidationFailed(message, field_errors={"meetingUrl": [message]}) from None
        return "", meeting_url[:500]
    raise ValidationFailed("Choose in person or virtual.", field_errors={"mode": ["Required."]})


def clean_note(note: str) -> str:
    return strip_controls(note, keep_newlines=True).strip()[:MAX_NOTE]


def check_sender(ctx, sender_id) -> str | None:
    if not sender_id:
        return None
    from apps.companies.models import SenderAddress

    ok = SenderAddress.objects.filter(
        pk=sender_id, company_id=ctx.company.pk, status="active"
    ).exists()
    if not ok:
        raise ValidationFailed(
            "Choose one of the company's sender addresses.",
            field_errors={"senderId": ["Choose a sender from the list."]},
        )
    return str(sender_id)


def require_future(starts_at: dt.datetime | None, *, field: str = "startsAt") -> dt.datetime:
    if starts_at is None:
        raise ValidationFailed(
            "Choose the date and time.", field_errors={field: ["Date and time are required."]}
        )
    if timezone.is_naive(starts_at):
        starts_at = timezone.make_aware(starts_at, dt.UTC)
    starts_at = starts_at.astimezone(dt.UTC)
    if starts_at <= timezone.now():
        raise ValidationFailed(
            "The interview must be in the future.",
            field_errors={field: ["Choose a time that has not passed."]},
        )
    return starts_at


def check_round(job, round_no: int) -> None:
    numbers = set()
    for item in job.rounds or []:
        try:
            numbers.add(int(item["no"]))
        except (KeyError, TypeError, ValueError):
            continue
    if round_no not in numbers:
        raise ValidationFailed(
            "That round is not set up for this job.",
            field_errors={"roundNo": ["Choose one of the job's rounds."]},
        )


def check_eligibility(application, round_no: int) -> None:
    """Can this application be scheduled for ``round_no`` now? Raises the 409/400 the caller would
    get. Used under the row lock by ``schedule_interview`` and, unlocked, by the bulk preview."""
    if not application.is_open:
        raise refused("This application is closed, so no interview can be scheduled.")
    check_round(application.job_post, round_no)
    live = (
        Interview.objects.filter(application_id=application.pk, round_no=round_no)
        .exclude(state="cancelled")
        .values_list("state", flat=True)
        .first()
    )
    if live == "scheduled":
        raise Conflict("Already scheduled for this round.", code="CONFLICT")
    if live is not None:
        raise Conflict(
            "This round already has an interview that is "
            f"{'postponed' if live == 'postponed' else 'completed'}. Reschedule it instead.",
            code="CONFLICT",
        )
    stage = application.stage
    if stage != "interview" and stage != "shortlisted" and not stage.startswith(CUSTOM_PREFIX):
        raise refused(
            "Interviews are scheduled from Shortlisted, a custom stage, or while the candidate "
            "is already in Interview."
        )
