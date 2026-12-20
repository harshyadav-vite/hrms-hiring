"""Changing an interview: reschedule, postpone, cancel, and the answer set by hand (U21 C2).

Each function takes the application's row lock, then the interview's, so two people (or a double
click) cannot interleave. ``sequence`` goes up on every change so calendars replace the old event.
Reschedule and postpone put the candidate's answer back to Awaiting (AS-32); cancel keeps it.
Changing a cancelled or completed interview is 409 ``STATE_NOT_ALLOWED``, which also makes a
repeated cancel or postpone safe.
"""

from __future__ import annotations

import datetime as dt

from django.db import transaction
from django.utils import timezone

from apps.applications.kernel import lock_application
from apps.applications.models import Application
from apps.interviews import emails, selectors
from apps.interviews.models import Interview
from apps.interviews.services import common
from apps.masters import selectors as masters
from core.base_models import check_unchanged, diff_changed, snapshot
from core.errors import StateNotAllowed, ValidationFailed
from core.events import record_event

MANAGE = selectors.MANAGE_KEY
TRACKED = (
    "starts_at",
    "duration_minutes",
    "mode",
    "venue",
    "meeting_url",
    "candidate_note",
    "state",
    "candidate_response",
)
MAX_REASON = 500


def _lock(ctx, interview_id) -> tuple[Interview, Application]:
    """Inside ``atomic()``: visibility check, then the application and interview row locks."""
    found = selectors.get_interview_for(ctx, interview_id, need=MANAGE)
    lock_application(found.application_id)
    interview = Interview.objects.select_for_update().get(pk=found.pk)
    application = Application.objects.select_related("job_post", "candidate", "company").get(
        pk=interview.application_id
    )
    return interview, application


def _too_long() -> ValidationFailed:
    message = f"Use {MAX_REASON} characters or fewer."
    return ValidationFailed(message, field_errors={"reason": [message]})


def _reason(text: str) -> str:
    cleaned = " ".join((text or "").split())
    if not cleaned:
        raise ValidationFailed("Enter the reason.", field_errors={"reason": ["Enter the reason."]})
    if len(cleaned) > MAX_REASON:
        raise _too_long()  # never cut a reason short without telling the person (U54)
    return cleaned


def _reset_response(interview: Interview) -> None:
    interview.candidate_response = "awaiting"
    interview.response_reason = ""
    interview.responded_at = None
    interview.response_source = None
    interview.responded_ip = None


def _require_open(application: Application) -> None:
    """A closed application (rejected, withdrawn, hired ...) gets no new time and no email; only a
    cancellation is still allowed so the calendar entry can be withdrawn."""
    if not application.is_open:
        raise StateNotAllowed("This application is closed, so the interview cannot be changed.")


def _require_changeable(interview: Interview) -> None:
    if interview.state == "cancelled":
        raise StateNotAllowed("This interview is cancelled, so it cannot be changed.")
    if interview.state == "completed":
        raise StateNotAllowed("This interview has already taken place.")


def _save(interview: Interview, ctx) -> None:
    interview.sequence += 1
    interview.updated_by = ctx.actor
    interview.save()


def _event(kind, ctx, interview, before, request, **extra) -> None:
    record_event(
        event_type=f"interviews.interview.{kind}",
        actor=ctx.actor,
        company=ctx.company,
        subject=interview,
        request=request,
        source=ctx.source,
        payload={
            **diff_changed(before, snapshot(interview, TRACKED)),
            "application_id": str(interview.application_id),
            **extra,
        },
    )


def reschedule_interview(
    ctx,
    interview_id,
    *,
    starts_at: dt.datetime | None = None,
    duration_minutes: int | None = None,
    mode: str | None = None,
    venue: str | None = None,
    meeting_url: str | None = None,
    candidate_note: str | None = None,
    sender_id=None,
    cc=(),
    bcc=(),
    expected_updated_at=None,
    request=None,
) -> Interview:
    """New time, length or place. From Postponed a new time is required and the state returns to
    Scheduled. The candidate gets ``interview_changed`` (rescheduled) with the updated .ics."""
    sender = common.check_sender(ctx, sender_id)
    with transaction.atomic():
        interview, application = _lock(ctx, interview_id)
        _require_changeable(interview)
        _require_open(application)
        check_unchanged(interview, expected_updated_at)
        before = snapshot(interview, TRACKED)
        old_starts_at = interview.starts_at

        if interview.state == "postponed" and starts_at is None:
            raise ValidationFailed(
                "Choose the new date and time.",
                field_errors={"startsAt": ["A postponed interview needs a new time."]},
            )
        if starts_at is not None:
            interview.starts_at = common.require_future(starts_at)
        if duration_minutes is not None:
            interview.duration_minutes = int(duration_minutes)
        new_mode = mode or interview.mode
        if mode is not None or venue is not None or meeting_url is not None:
            interview.venue, interview.meeting_url = common.clean_place(
                new_mode,
                interview.venue if venue is None else venue,
                interview.meeting_url if meeting_url is None else meeting_url,
            )
            interview.mode = new_mode
        if candidate_note is not None:
            interview.candidate_note = common.clean_note(candidate_note)
        interview.state = "scheduled"
        _reset_response(interview)
        if snapshot(interview, TRACKED) == {**before, "candidate_response": "awaiting"} and (
            before["state"] == "scheduled"
        ):
            raise ValidationFailed("Nothing has changed.")
        if sender:
            interview.sender_id = sender
        _save(interview, ctx)
        message = emails.send_changed(
            interview,
            application,
            change_kind="rescheduled",
            old_starts_at=old_starts_at,
            ctx=ctx,
            cc=cc,
            bcc=bcc,
            request=request,
        )
        _event("rescheduled", ctx, interview, before, request, message_id=str(message.pk))
    return interview


def postpone_interview(
    ctx,
    interview_id,
    *,
    reason: str,
    sender_id=None,
    cc=(),
    bcc=(),
    expected_updated_at=None,
    request=None,
) -> Interview:
    """No new time yet: state Postponed, answer back to Awaiting, candidate told (calendar entry
    withdrawn with a CANCEL until the new date is set). A later reschedule makes it Scheduled."""
    reason = _reason(reason)
    sender = common.check_sender(ctx, sender_id)
    with transaction.atomic():
        interview, application = _lock(ctx, interview_id)
        if interview.state != "scheduled":
            raise StateNotAllowed("Only a scheduled interview can be postponed.")
        _require_open(application)
        check_unchanged(interview, expected_updated_at)
        before = snapshot(interview, TRACKED)
        interview.state = "postponed"
        _reset_response(interview)
        if sender:
            interview.sender_id = sender
        _save(interview, ctx)
        message = emails.send_changed(
            interview,
            application,
            change_kind="postponed",
            old_starts_at=interview.starts_at,
            ctx=ctx,
            cc=cc,
            bcc=bcc,
            request=request,
        )
        _event(
            "postponed",
            ctx,
            interview,
            before,
            request,
            reason=reason,
            reason_source=masters.reason_source(ctx.company, "interview_postpone", reason),
            message_id=str(message.pk),
        )
    return interview


def cancel_interview(
    ctx,
    interview_id,
    *,
    reason: str,
    sender_id=None,
    cc=(),
    bcc=(),
    expected_updated_at=None,
    request=None,
) -> Interview:
    """Cancel a scheduled or postponed interview. The application stays in Interview; the
    candidate gets ``interview_changed`` (cancelled) with a cancelled .ics. A new round can then be
    scheduled for the same application and round."""
    reason = _reason(reason)
    sender = common.check_sender(ctx, sender_id)
    with transaction.atomic():
        interview, application = _lock(ctx, interview_id)
        if interview.state not in ("scheduled", "postponed"):
            raise StateNotAllowed("Only a scheduled or postponed interview can be cancelled.")
        check_unchanged(interview, expected_updated_at)
        before = snapshot(interview, TRACKED)
        interview.state = "cancelled"
        if sender:
            interview.sender_id = sender
        _save(interview, ctx)
        message = emails.send_changed(
            interview,
            application,
            change_kind="cancelled",
            old_starts_at=interview.starts_at,
            ctx=ctx,
            cc=cc,
            bcc=bcc,
            request=request,
        )
        _event(
            "cancelled",
            ctx,
            interview,
            before,
            request,
            reason=reason,
            reason_source=masters.reason_source(ctx.company, "interview_cancel", reason),
            message_id=str(message.pk),
        )
    return interview


def set_response(ctx, interview_id, *, response: str, reason: str = "", request=None) -> Interview:
    """The recruiter records the candidate's answer from a phone call (``response_source=staff``).
    Only while the interview is Scheduled. The same answer again changes nothing."""
    if response not in ("confirmed", "declined"):
        raise ValidationFailed("Choose Confirmed or Declined.")
    reason = " ".join((reason or "").split())
    if len(reason) > MAX_REASON:
        raise _too_long()
    if response == "declined" and not reason:
        raise ValidationFailed(
            "Enter the reason the candidate gave.",
            field_errors={"reason": ["A reason is required when the candidate cannot attend."]},
        )
    if response == "confirmed":
        reason = ""
    with transaction.atomic():
        interview, application = _lock(ctx, interview_id)
        if interview.state != "scheduled":
            raise StateNotAllowed("Only a scheduled interview can be answered.")
        _require_open(application)
        if interview.candidate_response == response and interview.response_reason == reason:
            return interview
        before = snapshot(interview, (*TRACKED, "response_reason", "response_source"))
        interview.candidate_response = response
        interview.response_reason = reason
        interview.responded_at = timezone.now()
        interview.response_source = "staff"
        interview.responded_ip = None
        interview.updated_by = ctx.actor
        interview.save()
        record_event(
            event_type="interviews.interview.response_set",
            actor=ctx.actor,
            company=ctx.company,
            subject=interview,
            request=request,
            source=ctx.source,
            payload={
                **diff_changed(
                    before,
                    snapshot(interview, (*TRACKED, "response_reason", "response_source")),
                ),
                "application_id": str(interview.application_id),
                **(
                    {
                        "reason_source": masters.reason_source(
                            ctx.company, "interview_cant_attend", reason
                        )
                    }
                    if reason
                    else {}
                ),
            },
        )
    return interview
