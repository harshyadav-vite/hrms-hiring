"""Scheduling: one interview (``schedule_interview``) or a day of slots (``bulk_schedule``).

Stage rule (AS-13, CONTRACTS 5.2): from Shortlisted or a custom sub-stage the application moves to
Interview through ``move_stage(source="interviews.schedule")``; an application already in Interview
gets another round without a move. Everything else is 409 ``STAGE_TRANSITION_NOT_ALLOWED``. One live
(not cancelled) interview per application and round: a second one is 409 ``CONFLICT``.
"""

from __future__ import annotations

import datetime as dt

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.applications.kernel import lock_application, move_stage
from apps.applications.models import Application
from apps.applications.scoping import get_application_for, visible_applications
from apps.applications.selectors import filter_spec_for
from apps.interviews import emails
from apps.interviews.models import Interview, InterviewBatch
from apps.interviews.services import common
from apps.interviews.slots import compute_slots
from core.bulk import ASYNC_THRESHOLD, Rejected, resolve_selection, run_bulk
from core.errors import Conflict, DomainError, ValidationFailed
from core.events import record_event

MANAGE = "interviews.manage"


def schedule_interview(
    ctx,
    application_id,
    *,
    round_no: int,
    starts_at: dt.datetime | None,
    duration_minutes: int = 30,
    mode: str,
    venue: str = "",
    meeting_url: str = "",
    candidate_note: str = "",
    sender_id=None,
    cc=(),
    bcc=(),
    batch_id=None,
    request=None,
) -> Interview:
    """Schedule ``application`` for ``round_no`` and email the invitation with its .ics.

    Runs in one transaction under the application's row lock, so a second identical call finds the
    live interview and gets 409 ``CONFLICT``; a failed email (bad CC domain) undoes everything.
    """
    from apps.companies.services.setup import require_setup_complete

    require_setup_complete(ctx.company)
    venue, meeting_url = common.clean_place(mode, venue, meeting_url)
    sender = common.check_sender(ctx, sender_id)
    note = common.clean_note(candidate_note)
    with transaction.atomic():
        found = get_application_for(ctx, application_id, need=MANAGE)
        application = lock_application(found.pk)
        application = Application.objects.select_related("job_post", "candidate", "company").get(
            pk=application.pk
        )
        common.check_eligibility(application, round_no)
        starts_at = common.require_future(starts_at)
        if not 5 <= int(duration_minutes) <= 480:
            raise ValidationFailed(
                "The interview length must be between 5 and 480 minutes.",
                field_errors={"durationMinutes": ["Use 5 to 480 minutes."]},
            )
        if application.stage != "interview":
            move_stage(
                application=application,
                to_stage="interview",
                source="interviews.schedule",
                ctx=ctx,
                request=request,
            )
        now = timezone.now()
        try:
            with transaction.atomic():
                interview = Interview.objects.create(
                    application=application,
                    batch_id=batch_id,
                    round_no=round_no,
                    starts_at=starts_at,
                    duration_minutes=int(duration_minutes),
                    mode=mode,
                    venue=venue,
                    meeting_url=meeting_url,
                    candidate_note=note,
                    invited_at=now,
                    sender_id=sender,
                    created_by=ctx.actor,
                    updated_by=ctx.actor,
                )
        except IntegrityError:
            raise Conflict("Already scheduled for this round.", code="CONFLICT") from None
        message = emails.send_invitation(
            interview, application, ctx=ctx, cc=cc, bcc=bcc, request=request
        )
        record_event(
            event_type="interviews.interview.scheduled",
            actor=ctx.actor,
            company=ctx.company,
            subject=interview,
            request=request,
            source=ctx.source,
            payload={
                "application_id": str(application.pk),
                "round_no": round_no,
                "starts_at": starts_at.isoformat(),
                "mode": mode,
                "batch_id": str(batch_id) if batch_id else None,
                "message_id": str(message.pk),
            },
        )
    return interview


# --- bulk -------------------------------------------------------------------------------------


def _parse_dt(value) -> dt.datetime | None:
    if not value:
        return None
    return dt.datetime.fromisoformat(value) if isinstance(value, str) else value


def schedule_row(item, ctx, request=None, **params) -> None:
    """The ``run_bulk`` row function (module level, params JSON-safe)."""
    slot = (params.get("slots") or {}).get(str(item))
    schedule_interview(
        ctx,
        item,
        round_no=params["round_no"],
        starts_at=_parse_dt(slot),
        duration_minutes=params["duration_minutes"],
        mode=params["mode"],
        venue=params["venue"],
        meeting_url=params["meeting_url"],
        candidate_note=params["candidate_note"],
        sender_id=params["sender_id"],
        cc=params["cc"],
        bcc=params["bcc"],
        batch_id=params["batch_id"],
        request=request,
    )


def resolve_bulk_selection(ctx, data: dict) -> list:
    """The selection in request order. Ids outside the caller's scope become per-row NOT_FOUND."""
    ids = data.get("ids")
    if ids is None:
        ids = data.get("application_ids")
    body: dict = {}
    if ids is not None:
        body["ids"] = ids
    if data.get("filter") is not None:
        body["filter"] = data["filter"]
    selection = resolve_selection(
        body,
        queryset=visible_applications(ctx, need=MANAGE),
        spec=filter_spec_for(ctx),
    )
    if len([s for s in selection if not isinstance(s, Rejected)]) > ASYNC_THRESHOLD:
        raise ValidationFailed(
            f"Select at most {ASYNC_THRESHOLD} rows at a time.", code="TOO_MANY_ROWS"
        )
    return selection


def _job_of(selection: list):
    ids = [s for s in selection if not isinstance(s, Rejected)]
    if not ids:
        return None
    jobs = {
        j
        for j in Application.objects.filter(pk__in=ids)
        .values_list("job_post_id", flat=True)
        .distinct()
    }
    if len(jobs) > 1:
        raise ValidationFailed(
            "Choose applicants of one job at a time: each job has its own rounds.",
            field_errors={"ids": ["Select applicants of a single job."]},
        )
    from apps.jobs.models import JobPost

    return JobPost.objects.get(pk=next(iter(jobs)))


def _eligible_ids(selection: list, round_no: int) -> tuple[list, dict]:
    """(ids that can be scheduled, {id: reason it cannot}) without taking locks."""
    ok, why = [], {}
    apps = {
        a.pk: a
        for a in Application.objects.select_related("job_post").filter(
            pk__in=[s for s in selection if not isinstance(s, Rejected)]
        )
    }
    for item in selection:
        if isinstance(item, Rejected):
            why[str(item.id)] = item.detail
            continue
        try:
            common.check_eligibility(apps[item], round_no)
            ok.append(item)
        except DomainError as exc:
            why[str(item)] = exc.detail
    return ok, why


def _slot_map(data: dict, eligible: list) -> dict[str, dt.datetime]:
    """Edited slots from the dialog win; otherwise they are computed in selection order (H04)."""
    given = data.get("slots")
    if given is not None:
        out = {}
        for entry in given:
            out[str(entry["application_id"])] = common.require_future(
                entry["starts_at"], field="slots"
            )
        return out
    starts = compute_slots(
        date=data["date"],
        first_slot=data["first_slot"],
        gap_minutes=data["gap_minutes"],
        count=len(eligible),
        break_start=data.get("break_start"),
        break_end=data.get("break_end"),
    )
    return {str(item): start for item, start in zip(eligible, starts, strict=True)}


def preview_bulk(ctx, data: dict) -> dict:
    """The slots the dialog shows, without writing anything. Rows that cannot be scheduled are
    listed with the reason and take no slot."""
    selection = resolve_bulk_selection(ctx, data)
    job = _job_of(selection)
    eligible, why = _eligible_ids(selection, data["round_no"])
    slots = _slot_map({**data, "slots": None}, eligible)
    names = {
        a.pk: a
        for a in Application.objects.select_related("candidate").filter(
            pk__in=[s for s in selection if not isinstance(s, Rejected)]
        )
    }
    rows = []
    for item in selection:
        key = str(item.id if isinstance(item, Rejected) else item)
        app = None if isinstance(item, Rejected) else names.get(item)
        start = slots.get(key)
        rows.append(
            {
                "application_id": key,
                "number": app.number if app else "",
                "candidate_name": app.candidate.full_name if app else "",
                "eligible": key in slots,
                "reason": why.get(key, ""),
                "starts_at": start.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
                if start
                else None,
                "ends_at": (start + dt.timedelta(minutes=data["gap_minutes"]))
                .astimezone(dt.UTC)
                .isoformat()
                .replace("+00:00", "Z")
                if start
                else None,
            }
        )
    return {
        "job_id": str(job.pk) if job else None,
        "job_title": job.title if job else "",
        "slots": rows,
    }


def bulk_schedule(ctx, data: dict, *, request=None) -> dict:
    """Schedule the selection for one day: one ``InterviewBatch``, one email per candidate, a
    per-row result. Run twice, every row fails ``CONFLICT`` (one live interview per round)."""
    place_venue, place_url = common.clean_place(
        data["mode"], data.get("venue", ""), data.get("meeting_url", "")
    )
    common.check_sender(ctx, data.get("sender_id"))
    selection = resolve_bulk_selection(ctx, data)
    job = _job_of(selection)
    eligible, _ = _eligible_ids(selection, data["round_no"])
    slots = _slot_map(data, eligible)
    batch = None
    if job is not None:
        batch = InterviewBatch.objects.create(
            job_post=job,
            round_no=data["round_no"],
            date=data["date"],
            mode=data["mode"],
            venue=place_venue,
            meeting_url=place_url,
            created_by=ctx.actor,
            updated_by=ctx.actor,
        )
    params = {
        "round_no": data["round_no"],
        "duration_minutes": data["gap_minutes"],  # slot length = gap (H04)
        "mode": data["mode"],
        "venue": place_venue,
        "meeting_url": place_url,
        "candidate_note": data.get("candidate_note", ""),
        "sender_id": str(data["sender_id"]) if data.get("sender_id") else None,
        "cc": list(data.get("cc") or []),
        "bcc": list(data.get("bcc") or []),
        "batch_id": str(batch.pk) if batch else None,
        "slots": {k: v.isoformat() for k, v in slots.items()},
    }
    result = run_bulk(
        selection,
        schedule_row,
        ctx,
        "interviews.interview.bulk_scheduled",
        request=request,
        params=params,
        extra={"batch_id": params["batch_id"], "round_no": data["round_no"]},
    )
    if batch is not None and result["succeeded"] == 0:
        batch.delete()  # nothing was scheduled: do not leave an empty interview day behind
        batch = None
    result["batch_id"] = str(batch.pk) if batch else None
    return result
