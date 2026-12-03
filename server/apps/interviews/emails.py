"""Interview emails and the .ics attached to them (CONTRACTS 4.16, D01-D03).

Everything here goes through ``send_email``. Contexts hold only what the candidate may see: no
panel, no staff names, nothing about the test set. The calendar event uses ``<interview id>@hrms``
as UID so every update replaces the same entry; ``sequence`` is the interview's own counter.
"""

from __future__ import annotations

import datetime as dt

from apps.companies.models import SenderAddress
from apps.interviews import links
from apps.interviews.models import Interview
from apps.interviews.textclean import strip_controls
from core.formatting import fmt_date_long, fmt_time
from core.messaging import send_email
from core.messaging.ics import IcsEvent

MODE_LABELS = {"in_person": "In person", "virtual": "Virtual"}


def round_name(job, round_no: int) -> str:
    for item in job.rounds or []:
        try:
            if int(item["no"]) == int(round_no):
                return strip_controls(str(item.get("name") or "")).strip() or f"Round {round_no}"
        except (KeyError, TypeError, ValueError):
            continue
    return f"Round {round_no}"


def sender_name(company_id, sender_id) -> str:
    if not sender_id:
        return ""
    row = SenderAddress.objects.filter(pk=sender_id, company_id=company_id).first()
    return row.from_name if row else ""


def ends_at(interview: Interview) -> dt.datetime:
    return interview.starts_at + dt.timedelta(minutes=interview.duration_minutes)


def ics_event(interview: Interview, application, *, cancelled: bool = False) -> IcsEvent:
    job = application.job_post
    title = strip_controls(job.title)
    where = strip_controls(
        interview.venue if interview.mode == "in_person" else interview.meeting_url
    )
    lines = [
        f"{title} at {strip_controls(application.company.name)}",
        f"Round: {round_name(job, interview.round_no)}",
        f"Mode: {MODE_LABELS.get(interview.mode, interview.mode)}",
    ]
    if where:
        lines.append(f"{'Venue' if interview.mode == 'in_person' else 'Meeting link'}: {where}")
    if interview.candidate_note:
        lines.append(f"Note: {strip_controls(interview.candidate_note, keep_newlines=True)}")
    return IcsEvent(
        uid=f"{interview.pk}@hrms",
        starts_at=interview.starts_at,
        ends_at=ends_at(interview),
        summary=f"Interview: {title} ({round_name(job, interview.round_no)})",
        location=where or "",
        description="\n".join(lines),
        sequence=interview.sequence,
        cancelled=cancelled,
    )


def _base_context(interview: Interview, application, *, name: str) -> dict:
    candidate = application.candidate
    return {
        "candidate_name": candidate.full_name,
        "job_title": application.job_post.title,
        "application_number": application.number,
        "status_link": links.status_link(application),
        "sender_name": name,
        "date_long": fmt_date_long(interview.starts_at),
        "time": fmt_time(interview.starts_at),
        "venue": interview.venue if interview.mode == "in_person" else "",
        "meeting_link": interview.meeting_url if interview.mode == "virtual" else "",
    }


def send_invitation(interview: Interview, application, *, ctx, cc=(), bcc=(), request=None):
    name = sender_name(application.company_id, interview.sender_id)
    context = {
        **_base_context(interview, application, name=name),
        "mode": MODE_LABELS.get(interview.mode, interview.mode),
        "round_name": round_name(application.job_post, interview.round_no),
        "confirm_link": links.confirm_link(application, interview.pk),
    }
    return send_email(
        company_id=application.company_id,
        email_type="interview_invitation",
        to=[application.candidate.email],
        cc=list(cc),
        bcc=list(bcc),
        sender_id=interview.sender_id,
        context=context,
        ics=ics_event(interview, application),
        application_id=application.pk,
        candidate_id=application.candidate_id,
        triggered_by=ctx.actor,
        request=request,
    )


def send_changed(
    interview: Interview,
    application,
    *,
    change_kind: str,
    old_starts_at: dt.datetime,
    ctx,
    cc=(),
    bcc=(),
    request=None,
):
    """``rescheduled`` re-sends the event (REQUEST, sequence+1). ``postponed`` and ``cancelled``
    send a CANCEL: a postponed interview has no time, so it leaves the candidate's calendar until
    the new date comes (same UID, higher sequence)."""
    name = sender_name(application.company_id, interview.sender_id)
    context = {
        **_base_context(interview, application, name=name),
        "change_kind": change_kind,
        "old_date_long": fmt_date_long(old_starts_at),
        "old_time": fmt_time(old_starts_at),
    }
    if change_kind != "rescheduled":
        context.update(date_long="", time="", venue="", meeting_link="")
    return send_email(
        company_id=application.company_id,
        email_type="interview_changed",
        to=[application.candidate.email],
        cc=list(cc),
        bcc=list(bcc),
        sender_id=interview.sender_id,
        context=context,
        ics=ics_event(interview, application, cancelled=change_kind != "rescheduled"),
        application_id=application.pk,
        candidate_id=application.candidate_id,
        triggered_by=ctx.actor if ctx is not None else None,
        request=request,
    )


def send_reminder(interview: Interview, application, *, kind: str, dedupe_key: str):
    """System send (no staff actor). ``kind`` is ``evening_before`` or ``nudge``."""
    name = sender_name(application.company_id, interview.sender_id)
    context = {
        **_base_context(interview, application, name=name),
        "kind": kind,
        "confirm_link": links.confirm_link(application, interview.pk),
    }
    return send_email(
        company_id=application.company_id,
        email_type="interview_reminder",
        to=[application.candidate.email],
        sender_id=interview.sender_id,
        context=context,
        application_id=application.pk,
        candidate_id=application.candidate_id,
        dedupe_key=dedupe_key,
    )


def organizer_email(application, interview: Interview) -> str:
    """The mailbox shown as organizer in a downloaded .ics: the interview sender, else the
    company default sender, else a no-reply on the first company domain."""
    rows = SenderAddress.objects.filter(company_id=application.company_id, status="active")
    sender = None
    if interview.sender_id:
        sender = rows.filter(pk=interview.sender_id).first()
    if sender is None:
        sender = rows.filter(is_default=True).first()
    if sender is not None:
        return sender.from_email
    domains = application.company.allowed_email_domains or ["example.invalid"]
    return f"no-reply@{domains[0]}"
