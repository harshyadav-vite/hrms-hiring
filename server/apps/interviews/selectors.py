"""Read side of interviews (U21): the list, rows, the status-page section, ``nextInterview``.

Visibility starts from ``visible_applications(ctx, need="interviews.view")`` (CONTRACTS 5.3): HR
admin, recruiter and technical admin see the company, a hiring manager their jobs, a panel member
only the applications of jobs they sit on that have a live interview. Another company's rows are
never reachable (404).
"""

from __future__ import annotations

import datetime as dt
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.utils import timezone

from apps.applications.models import Application
from apps.applications.scoping import get_application_for, visible_applications
from apps.interviews.emails import round_name
from apps.interviews.models import Interview
from core.errors import NotFound
from core.filters import (
    DateRangeFilter,
    EnumFilter,
    FilterSpec,
    RelationFilter,
)

VIEW_KEY = "interviews.view"
MANAGE_KEY = "interviews.manage"
STATES = ("scheduled", "postponed", "cancelled", "completed")
RESPONSES = ("awaiting", "confirmed", "declined")
MODES = ("in_person", "virtual")


def _iso(value: dt.datetime | None) -> str | None:
    return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z") if value else None


def interviews_for_application(application_id) -> QuerySet[Interview]:
    """Every interview of an application, oldest round first (used by U25/U26/U27)."""
    return Interview.objects.filter(application_id=application_id).order_by(
        "round_no", "starts_at", "id"
    )


def with_related(qs: QuerySet[Interview]) -> QuerySet[Interview]:
    return qs.select_related("application", "application__candidate", "application__job_post")


def visible_interviews(ctx) -> QuerySet[Interview]:
    apps = visible_applications(ctx, need=VIEW_KEY).values("pk")
    return Interview.objects.filter(application_id__in=apps, application__company_id=ctx.company.pk)


def filter_spec() -> FilterSpec:
    return FilterSpec(
        fields={
            "jobId": RelationFilter("application__job_post_id"),
            "applicationId": RelationFilter("application_id"),
            "batchId": RelationFilter("batch_id"),
            "state": EnumFilter("state", choices=STATES),
            "response": EnumFilter("candidate_response", choices=RESPONSES),
            "mode": EnumFilter("mode", choices=MODES),
            "startsAt": DateRangeFilter("starts_at"),
        },
        search=["application__candidate__full_name", "application__number", "venue"],
        sort={
            "startsAt": "starts_at",
            "candidateName": "application__candidate__full_name",
            "number": "application__number",
            "state": "state",
            "response": "candidate_response",
            "roundNo": "round_no",
        },
        default_sort="startsAt",
    )


def get_interview_for(ctx, interview_id, *, need: str) -> Interview:
    """The interview if its application is visible with ``need``: 404 for anything in another
    company or outside scope, 403 when visible but ``need`` is missing (``get_application_for``)."""
    try:
        found = (
            Interview.objects.filter(pk=interview_id, application__company_id=ctx.company.pk)
            .values_list("application_id", flat=True)
            .first()
        )
    except (ValueError, TypeError, ValidationError):
        found = None
    if found is None:
        raise NotFound("We could not find that interview.")
    get_application_for(ctx, found, need=need)
    return Interview.objects.select_related(
        "application", "application__candidate", "application__job_post"
    ).get(pk=interview_id)


def is_flagged(interview: Interview) -> bool:
    """A declined, still scheduled interview needs the recruiter (shown red in the list)."""
    return interview.state == "scheduled" and interview.candidate_response == "declined"


def row_payload(interview: Interview) -> dict:
    application = interview.application
    job = application.job_post
    return {
        "id": str(interview.pk),
        "application_id": str(application.pk),
        "number": application.number,
        "candidate_name": application.candidate.full_name,
        "job_id": str(job.pk),
        "job_title": job.title,
        "round_no": interview.round_no,
        "round_name": round_name(job, interview.round_no),
        "starts_at": _iso(interview.starts_at),
        "duration_minutes": interview.duration_minutes,
        "mode": interview.mode,
        "venue": interview.venue,
        "meeting_url": interview.meeting_url,
        "candidate_note": interview.candidate_note,
        "state": interview.state,
        "response": interview.candidate_response,
        "response_reason": interview.response_reason,
        "responded_at": _iso(interview.responded_at),
        "response_source": interview.response_source,
        "batch_id": str(interview.batch_id) if interview.batch_id else None,
        "invited_at": _iso(interview.invited_at),
        "flagged": is_flagged(interview),
        "sender_id": str(interview.sender_id) if interview.sender_id else None,
        "updated_at": _iso(interview.updated_at),
    }


def next_interview_summary(application: Application, ctx) -> dict:
    """``summary.nextInterview``: the soonest upcoming scheduled interview."""
    nxt = (
        Interview.objects.filter(application=application, state="scheduled")
        .filter(starts_at__gte=timezone.now())
        .order_by("starts_at")
        .first()
    )
    if nxt is None:
        return {"next": None}
    return {
        "next": {
            "id": str(nxt.pk),
            "round_name": round_name(application.job_post, nxt.round_no),
            "starts_at": _iso(nxt.starts_at),
            "mode": nxt.mode,
            "response": nxt.candidate_response,
        }
    }


# --- the candidate's status-page section (CONTRACTS 6, 8.2) ---------------------------------


def can_respond(interview: Interview, application: Application, now: dt.datetime) -> bool:
    return (
        application.is_open
        and interview.state == "scheduled"
        and interview.starts_at > now
        and interview.candidate_response == "awaiting"
    )


def public_interview_item(interview: Interview, application: Application, now) -> dict:
    """One card. Listed fields only: no panel, batch, staff or sender ids, nothing about the test
    set beyond the fixed sentence the client shows."""
    job = application.job_post
    ends = interview.starts_at + dt.timedelta(minutes=interview.duration_minutes)
    return {
        "id": str(interview.pk),
        "round_name": round_name(job, interview.round_no),
        "starts_at": _iso(interview.starts_at),
        "ends_at": _iso(ends),
        "mode": interview.mode,
        "venue": interview.venue if interview.mode == "in_person" else "",
        "meeting_url": interview.meeting_url if interview.mode == "virtual" else "",
        "candidate_note": interview.candidate_note,
        "written_test_first": True,
        "state": interview.state,
        "response": interview.candidate_response,
        # What staff typed after a phone call is an internal note: it never reaches the candidate.
        "response_reason": (
            "" if interview.response_source == "staff" else interview.response_reason
        ),
        "can_respond": can_respond(interview, application, now),
        # Relative to /api/v1/public/applications/<token>/ (a provider never sees the raw token).
        "ics_url": f"interviews/{interview.pk}/ics",
    }


def public_interviews_section(application: Application) -> dict | None:
    """The ``interviews`` status section (provider id ``interviews``, order 10). ``None`` when the
    candidate has no visible interview. Completed ones are omitted (attendance is internal)."""
    now = timezone.now()
    rows = (
        interviews_for_application(application.pk)
        .exclude(state="completed")
        .order_by("starts_at", "id")
    )
    items = [public_interview_item(i, application, now) for i in rows]
    return {"items": items} if items else None


def parse_id(raw) -> UUID | None:
    try:
        return UUID(str(raw))
    except (ValueError, TypeError):
        return None
