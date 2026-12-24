"""Read side of interviews (U21): the list, rows, the status-page section, ``nextInterview``.

Visibility starts from ``visible_applications(ctx, need="interviews.view")`` (CONTRACTS 5.3): HR
admin, recruiter and technical admin see the company, a hiring manager their jobs, a panel member
only the applications of jobs they sit on that have a live interview. Another company's rows are
never reachable (404).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.utils import timezone

from apps.applications.models import Answer, Application
from apps.applications.scoping import get_application_for, visible_applications
from apps.interviews.emails import round_name
from apps.interviews.models import (
    Interview,
    InterviewBatch,
    InterviewDecision,
    NegotiatedSalary,
)
from core.errors import NotFound
from core.filters import (
    DateRangeFilter,
    EnumFilter,
    FilterSpec,
    RelationFilter,
)

VIEW_KEY = "interviews.view"
MANAGE_KEY = "interviews.manage"
ATTENDANCE_KEY = "interviews.attendance"
PACKET_KEY = "interviews.packet.view"
DECIDE_KEY = "interviews.decide"
SCORE_KEY = "assessments.score"
FORWARD_KEY = "salary.forward"
SALARY_VIEW_KEY = "salary.view"
STATES = ("scheduled", "postponed", "cancelled", "completed")
RESPONSES = ("awaiting", "confirmed", "declined")
MODES = ("in_person", "virtual")


def iso(value: dt.datetime | None) -> str | None:
    return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z") if value else None


_iso = iso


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
            "attendance": EnumFilter("attendance", choices=("present", "absent")),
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
        "attendance": interview.attendance,
        "is_open": application.is_open,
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


def enrich_list_rows(ctx, payloads: list[dict]) -> list[dict]:
    """Add what a list row needs to act on it, for one page, in a constant number of queries:

    * ``can``: what the viewer holds on that row's job (``packet`` opens the interview packet,
      ``attendance`` marks Present / Absent), by the same rules as ``job_permissions``;
    * ``decision``: the panel's latest decision value, only where the viewer may open the packet
      (decisions are team-only data).
    """
    from apps.jobs.models import JobPost
    from apps.jobs.scoping import job_permissions_for

    if not payloads:
        return payloads
    jobs = JobPost.objects.filter(
        pk__in={p["job_id"] for p in payloads}, company_id=ctx.company.pk
    ).only("id", "company_id", "department_id", "hiring_manager_id")
    keys_by_job = {str(pk): keys for pk, keys in job_permissions_for(ctx, jobs).items()}
    packet_ids = [
        p["id"] for p in payloads if PACKET_KEY in keys_by_job.get(p["job_id"], frozenset())
    ]
    decided = {
        str(interview_id): decision
        for interview_id, decision in InterviewDecision.objects.filter(
            interview_id__in=packet_ids, superseded_by__isnull=True
        ).values_list("interview_id", "decision")
    }
    for p in payloads:
        keys = keys_by_job.get(p["job_id"], frozenset())
        p["can"] = {"packet": PACKET_KEY in keys, "attendance": ATTENDANCE_KEY in keys}
        p["decision"] = decided.get(p["id"]) if p["can"]["packet"] else None
    return payloads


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
        and application.company.status == "active"  # AS-281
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


# --- interview day: the batch list, decisions and the packet (U25) ----------------------------


def _number(value: Decimal | None) -> float | None:
    """Scores and marks go on the wire as JSON numbers with at most one decimal (H10)."""
    return None if value is None else float(value)


def _person(user) -> dict | None:
    return {"id": str(user.pk), "name": user.full_name} if user is not None else None


def _by_name(user) -> str:
    return (user.full_name or "").lower()


def _superseded_by_a_later_no(application, interview) -> bool:
    """Mirror of the salary rule: an earlier round's Qualified no longer counts once a later
    round decided Not qualified (the last round's own decision always stands)."""
    from apps.interviews.kernel import last_round_no, latest_decision

    if interview.round_no == last_round_no(application.job_post):
        return False
    newest = latest_decision(application.pk)
    return newest is not None and newest.decision == "not_qualified"


def is_panel_member(ctx, job) -> bool:
    return ctx.user is not None and job.panel.filter(pk=ctx.user.pk).exists()


def documents_requested(application_id) -> bool:
    """H11: once documents were requested (any state but cancelled) decisions are locked."""
    from apps.documents.models import DocumentRequest

    return (
        DocumentRequest.objects.filter(application_id=application_id)
        .exclude(state="cancelled")
        .exists()
    )


def batch_payload(ctx, batch_id) -> dict:
    """One interview day (CONTRACTS 12.10): the batch and its slots in time order, with candidate
    name, number, the candidate's reply and the attendance. No contact details, no salary."""
    from apps.jobs.scoping import get_job_for, job_permissions

    parsed = parse_id(batch_id)
    batch = (
        InterviewBatch.objects.filter(pk=parsed, job_post__company_id=ctx.company.pk)
        .select_related("job_post")
        .first()
        if parsed
        else None
    )
    if batch is None:
        raise NotFound("We could not find that interview day.")
    job = get_job_for(ctx, batch.job_post_id, need=VIEW_KEY)
    keys = job_permissions(ctx, job)
    rows = list(
        with_related(visible_interviews(ctx).filter(batch=batch))
        .exclude(state="cancelled")
        .order_by("starts_at", "id")
    )
    decided: dict = {}
    if PACKET_KEY in keys:
        for row in InterviewDecision.objects.filter(
            interview_id__in=[r.pk for r in rows], superseded_by__isnull=True
        ):
            decided[row.interview_id] = row.decision
    tests: dict = {}
    if "assessments.score" in keys:
        from apps.assessments.models import AssessmentResult

        for application_id, attended in AssessmentResult.objects.filter(
            application_id__in=[r.application_id for r in rows], superseded_by__isnull=True
        ).values_list("application_id", "attended"):
            tests[application_id] = "marks" if attended else "did_not_take"
    slots = [
        {
            "interview_id": str(i.pk),
            "application_id": str(i.application_id),
            "number": i.application.number,
            "candidate_name": i.application.candidate.full_name,
            "starts_at": _iso(i.starts_at),
            "duration_minutes": i.duration_minutes,
            "state": i.state,
            "response": i.candidate_response,
            "attendance": i.attendance,
            "decision": decided.get(i.pk),
            # What the test result is, only for someone who may enter scores: "marks",
            # "did_not_take" or None (nothing entered yet).
            "test": tests.get(i.application_id),
            "is_open": i.application.is_open,
            "updated_at": _iso(i.updated_at),
        }
        for i in rows
    ]
    counts = {
        "total": len(slots),
        "present": sum(1 for s in slots if s["attendance"] == "present"),
        "absent": sum(1 for s in slots if s["attendance"] == "absent"),
        "unmarked": sum(1 for s in slots if s["attendance"] is None),
    }
    return {
        "id": str(batch.pk),
        "job_id": str(job.pk),
        "job_title": job.title,
        "round_no": batch.round_no,
        "round_name": round_name(job, batch.round_no),
        "date": batch.date.isoformat(),
        "mode": batch.mode,
        "venue": batch.venue,
        "meeting_url": batch.meeting_url,
        "can": {
            "attendance": ATTENDANCE_KEY in keys,
            "packet": PACKET_KEY in keys,
            "scores": "assessments.score" in keys,
        },
        "counts": counts,
        "slots": slots,
    }


def decision_payload(row: InterviewDecision, job, *, latest_ids: set) -> dict:
    return {
        "id": str(row.pk),
        "interview_id": str(row.interview_id),
        "round_no": row.round_no,
        "round_name": round_name(job, row.round_no),
        "decision": row.decision,
        "score": _number(row.score),
        "panel_present": [_person(u) for u in sorted(row.panel_present.all(), key=_by_name)],
        "note": row.note or "",
        "decided_by": _person(row.decided_by),
        "decided_at": _iso(row.created_at),
        "change_reason": row.change_reason,
        "supersedes_id": str(row.supersedes_id) if row.supersedes_id else None,
        "is_latest": row.pk in latest_ids,
    }


def decision_history(application) -> list[dict]:
    """Every decision of the application, oldest first, with ``isLatest`` marking the entries that
    count (one per interview). Team-only: notes are included, nothing here reaches a candidate."""
    rows = list(
        InterviewDecision.objects.filter(interview__application_id=application.pk)
        .select_related("decided_by")
        .prefetch_related("panel_present")
        .order_by("created_at", "id")
    )
    superseded = {r.supersedes_id for r in rows if r.supersedes_id}
    latest = {r.pk for r in rows if r.pk not in superseded}
    job = application.job_post
    return [decision_payload(r, job, latest_ids=latest) for r in rows]


def salary_forwarded_summary(application_id) -> dict | None:
    """What the panel and recruiter may know: that a salary was forwarded, when and by whom.
    Never the amount, the basis or the note."""
    row = (
        NegotiatedSalary.objects.filter(application_id=application_id, superseded_by__isnull=True)
        .select_related("forwarded_by")
        .first()
    )
    if row is None:
        return None
    return {"forwarded_at": _iso(row.created_at), "forwarded_by": row.forwarded_by.full_name}


def _latest_test_score(application: Application) -> dict | None:
    """The newest test result (U26 writes them) with the test set's maximum and pass marks. Read
    through the model only; the answer key and paper files are not touched."""
    from apps.assessments.models import AssessmentResult

    row = (
        AssessmentResult.objects.filter(application_id=application.pk, superseded_by__isnull=True)
        .select_related("assessment", "entered_by")
        .order_by("-assessment__version_no", "-created_at", "-id")
        .first()
    )
    if row is None:
        return None
    passed = None
    if row.attended and row.marks is not None and row.assessment.pass_marks is not None:
        passed = row.marks >= row.assessment.pass_marks
    return {
        "attended": row.attended,
        "marks": _number(row.marks),
        "max_marks": _number(row.assessment.max_marks),
        "pass_marks": _number(row.assessment.pass_marks),
        "passed": passed,
        "set_label": row.set_label,
        "remark": row.remark,
        "entered_by": row.entered_by.full_name,
        "entered_at": _iso(row.created_at),
    }


def _packet_test_set(job, *, can_score: bool) -> dict:
    """What the packet needs to show or enter written-test marks: whether the job has a test set
    and its limits. The paper labels (needed by the score form) go only to someone who may score;
    the answer key is never read."""
    from apps.assessments import selectors as assessment_selectors

    current = assessment_selectors.current_assessment(job)
    if current is None:
        return {"has_test_set": False, "max_marks": None, "pass_marks": None, "set_labels": []}
    return {
        "has_test_set": True,
        "max_marks": _number(current.max_marks),
        "pass_marks": _number(current.pass_marks),
        "set_labels": assessment_selectors.paper_labels(current) if can_score else [],
    }


def _experience_summary(application: Application) -> tuple[dict | None, str]:
    """Total experience and the current employer, read from the first ``experience`` question of
    the submitted form (none: nulls). Overlapping jobs are counted once."""
    schema = application.form_version.schema or {}
    qid = next(
        (
            q["id"]
            for section in schema.get("sections", [])
            for q in section.get("items", [])
            if q.get("type") == "experience"
        ),
        None,
    )
    if qid is None:
        return None, ""
    row = (
        Answer.objects.filter(application=application, question_id=qid, sensitive=False)
        .values_list("value", flat=True)
        .first()
    )
    if not isinstance(row, list) or not row:
        return None, ""
    spans: list[tuple[dt.date, dt.date]] = []
    today = timezone.localdate()
    employer = ""
    latest_end = None
    for item in row:
        if not isinstance(item, dict):
            continue
        try:
            start = dt.date.fromisoformat(str(item.get("from")))
            end = today if item.get("current") else dt.date.fromisoformat(str(item.get("to")))
        except (TypeError, ValueError):
            continue
        if end < start:
            continue
        spans.append((start, end))
        if latest_end is None or end >= latest_end:
            latest_end = end
            employer = " ".join(str(item.get("company") or "").split())[:200]
    if not spans:
        return None, employer
    spans.sort()
    days, cur_start, cur_end = 0, spans[0][0], spans[0][1]
    for start, end in spans[1:]:
        if start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            days += (cur_end - cur_start).days
            cur_start, cur_end = start, end
    days += (cur_end - cur_start).days
    months = days // 30
    return {"years": months // 12, "months": months % 12}, employer


def _resume(application: Application) -> dict | None:
    row = (
        Answer.objects.filter(application=application, question_id="qresume", sensitive=False)
        .values_list("value", flat=True)
        .first()
    )
    if isinstance(row, list) and row and isinstance(row[0], dict) and row[0].get("documentId"):
        return {
            "document_id": str(row[0]["documentId"]),
            "filename": row[0].get("filename", ""),
            "size_bytes": row[0].get("sizeBytes"),
        }
    return None


def _packet_interview(application: Application, interview: Interview | None) -> Interview | None:
    if interview is not None:
        return interview
    return (
        interviews_for_application(application.pk)
        .exclude(state="cancelled")
        .order_by("-round_no", "-created_at")
        .first()
    )


def packet_payload(ctx, application: Application, *, interview: Interview | None = None) -> dict:
    """The interview packet (H13, CONTRACTS 5.3): summary, test score, answers by section, resume
    id, decision history and what the viewer may do next.

    Contact is masked unless the viewer holds ``applications.contact.view`` on the job;
    compensation answers are never in the payload (ids only; the audited unmask call reads them);
    the negotiated salary is represented by "forwarded on / by" only; nothing of the test set's
    answer key is read.
    """
    from apps.applications.selectors import Viewer, answers_payload, contact_for
    from apps.jobs.scoping import job_permissions

    application = Application.objects.select_related(
        "job_post", "candidate", "form_version", "company"
    ).get(pk=application.pk)
    job = application.job_post
    viewer = Viewer(ctx)
    keys = job_permissions(ctx, job)
    focus = _packet_interview(application, interview)
    experience, employer = _experience_summary(application)
    answers = answers_payload(application, viewer)
    history = decision_history(application)
    locked = documents_requested(application.pk)
    panel = is_panel_member(ctx, job)

    focus_latest = (
        InterviewDecision.objects.filter(interview=focus, superseded_by__isnull=True)
        .prefetch_related("panel_present")
        .first()
        if focus is not None
        else None
    )
    interview_open = focus is not None and focus.state in ("scheduled", "completed")
    can_decide = (
        DECIDE_KEY in keys and panel and interview_open and application.is_open and not locked
    )
    can_forward = bool(
        FORWARD_KEY in keys
        and panel
        and interview_open
        and application.is_open
        and focus_latest is not None
        and focus_latest.decision == "qualified"
        and ctx.user.pk in {u.pk for u in focus_latest.panel_present.all()}
        and not _superseded_by_a_later_no(application, focus)
    )
    blocked = ""
    if DECIDE_KEY in keys and panel:
        if locked:
            blocked = (
                "Documents have been requested, so decisions are locked. "
                "The HR admin must cancel the request to change this decision."
            )
        elif not application.is_open:
            blocked = "This application is closed."
        elif not interview_open:
            blocked = "This interview is not scheduled, so no decision can be recorded."
    return {
        "application_id": str(application.pk),
        "job_id": str(job.pk),
        "summary": {
            "number": application.number,
            "candidate_name": application.candidate.full_name,
            **contact_for(application, viewer),
            "job_title": job.title,
            "experience": experience,
            "current_employer": employer,
            "stage": application.stage,
            "stage_label": viewer.stage_label(application.stage),
            "is_open": application.is_open,
        },
        "interview": None
        if focus is None
        else {
            "id": str(focus.pk),
            "round_no": focus.round_no,
            "round_name": round_name(job, focus.round_no),
            "starts_at": _iso(focus.starts_at),
            "duration_minutes": focus.duration_minutes,
            "mode": focus.mode,
            "venue": focus.venue,
            "state": focus.state,
            "attendance": focus.attendance,
            "batch_id": str(focus.batch_id) if focus.batch_id else None,
        },
        "test_score": _latest_test_score(application),
        "form": answers,
        "resume": _resume(application),
        "decisions": history,
        "score_max": _number(job.score_max),
        "panel": [_person(u) for u in sorted(job.panel.filter(status="active"), key=_by_name)],
        "salary_forwarded": salary_forwarded_summary(application.pk),
        "can_decide": can_decide,
        "can_forward_salary": can_forward,
        "decide_blocked_reason": blocked,
        "can_attend": ATTENDANCE_KEY in keys and focus is not None and focus.state == "scheduled",
        "can_score": SCORE_KEY in keys,
        "test_set": _packet_test_set(job, can_score=SCORE_KEY in keys),
        "can": {"print": "applications.print" in keys, "salary_view": SALARY_VIEW_KEY in keys},
    }
