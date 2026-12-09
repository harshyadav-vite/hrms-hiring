"""The panel's decision for a round (U25 C3, plan "The panel interview and decision").

One panel member records the outcome. Rules, all checked under the application's row lock:

* decision (Qualified, Not qualified, On hold) and a score are required; the score is on the job's
  scale (0..``score_max``) with at most one decimal (H10); ``SCORE_REQUIRED`` when it is missing;
* ``panelPresentIds`` has at least one id, every id sits on the job's panel and the person
  recording is among them (H12);
* a change is a new row that ``supersedes`` the old one and needs a reason; the latest counts. A
  repeat of the same values is 409 ``CONFLICT`` and writes nothing;
* once a document request exists (any state but cancelled) nothing can be recorded or changed:
  409 ``DECISION_LOCKED`` (H11); the HR admin cancels the request first.

Nothing here moves a stage: Qualified in the last round is only data that U22 gates on.
"""

from __future__ import annotations

import decimal
from decimal import Decimal

from django.db import transaction

from apps.accounts.models import User
from apps.applications.kernel import lock_application
from apps.interviews import selectors
from apps.interviews.models import DECISIONS, Interview, InterviewDecision
from apps.interviews.textclean import strip_controls
from core.errors import Conflict, StateNotAllowed, ValidationFailed
from core.events import record_event

MAX_NOTE = 2000
MAX_REASON = 500


def clean_score(raw, score_max: Decimal) -> Decimal:
    """The score as a one-decimal ``Decimal`` within 0..``score_max``."""
    if raw is None or (isinstance(raw, str) and not raw.strip()) or isinstance(raw, bool):
        raise ValidationFailed(
            "Enter the panel's score.",
            code="SCORE_REQUIRED",
            field_errors={"score": ["The score is required."]},
        )
    try:
        value = Decimal(str(raw).strip())
        if not value.is_finite():
            raise decimal.InvalidOperation
    except (decimal.InvalidOperation, ValueError):
        raise ValidationFailed(
            "Enter the score as a number.", field_errors={"score": ["Enter a number."]}
        ) from None
    if value != value.quantize(Decimal("0.1")):
        raise ValidationFailed(
            "Use at most one decimal place.", field_errors={"score": ["Use one decimal at most."]}
        )
    value = value.quantize(Decimal("0.1"))
    if value < 0 or value > score_max:
        message = f"Enter a score from 0 to {score_max.normalize():f}."
        raise ValidationFailed(message, field_errors={"score": [message]})
    return value


def clean_decision(raw) -> str:
    if raw not in DECISIONS:
        raise ValidationFailed(
            "Choose Qualified, Not qualified or On hold.",
            field_errors={"decision": ["Choose a decision."]},
        )
    return raw


def clean_note(raw) -> str:
    return strip_controls(raw, keep_newlines=True).strip()[:MAX_NOTE]


def _panel_present(job, ctx, ids) -> list[User]:
    """H12: at least one id, all on the job's panel, the recorder included."""
    wanted = list(dict.fromkeys(str(i) for i in (ids or [])))
    message = None
    if not wanted:
        message = "Tick at least one panel member who was present."
    users: list[User] = []
    if message is None:
        panel = {str(u.pk): u for u in job.panel.filter(status="active")}
        if any(i not in panel for i in wanted):
            message = "Only members of this job's panel can be marked present."
        else:
            users = [panel[i] for i in wanted]
            if ctx.user is None or str(ctx.user.pk) not in wanted:
                message = "You must be ticked as present to record the decision."
    if message is not None:
        raise ValidationFailed(message, field_errors={"panelPresentIds": [message]})
    return users


def record_decision(
    ctx,
    interview_id,
    *,
    decision,
    score,
    panel_present_ids,
    note: str = "",
    change_reason: str = "",
    request=None,
) -> InterviewDecision:
    with transaction.atomic():
        found = selectors.get_interview_for(ctx, interview_id, need=selectors.DECIDE_KEY)
        application = lock_application(found.application_id)
        interview = Interview.objects.select_for_update().get(pk=found.pk)
        job = application.job_post
        # The documents lock comes first: it is the more specific answer (H11).
        if selectors.documents_requested(application.pk):
            raise StateNotAllowed(
                "Documents have been requested for this candidate, so the decision is locked. "
                "The HR admin must cancel the request before it can change.",
                code="DECISION_LOCKED",
            )
        if not application.is_open:
            raise StateNotAllowed("This application is closed, so no decision can be recorded.")
        if interview.state not in ("scheduled", "completed"):
            raise StateNotAllowed(
                f"This interview is {interview.state}, so no decision can be recorded."
            )
        if not selectors.is_panel_member(ctx, job):
            raise ValidationFailed(
                "Only a member of this job's panel records the decision.",
                field_errors={"panelPresentIds": ["You are not on this job's panel."]},
            )
        value = clean_decision(decision)
        # H07: a no-show is not scored into Qualified or Not qualified, and an interview whose
        # attendance is not marked yet cannot be either. On hold stays open for the recruiter.
        if value in ("qualified", "not_qualified"):
            if interview.attendance is None:
                raise StateNotAllowed(
                    "Mark whether the candidate was present before recording this decision.",
                    code="ATTENDANCE_NOT_MARKED",
                )
            if interview.attendance != "present":
                raise StateNotAllowed(
                    "The candidate was marked absent, so only On hold can be recorded. "
                    "The recruiter decides what happens to a no-show.",
                    code="CANDIDATE_ABSENT",
                )
        points = clean_score(score, job.score_max)
        present = _panel_present(job, ctx, panel_present_ids)
        text = clean_note(note)
        reason = " ".join(strip_controls(change_reason).split())[:MAX_REASON]

        # The interview and application row locks above serialise writers of this chain.
        latest = (
            InterviewDecision.objects.filter(interview=interview, superseded_by__isnull=True)
            .prefetch_related("panel_present")
            .first()
        )
        if latest is not None:
            same = (
                latest.decision == value
                and latest.score == points
                and (latest.note or "") == text
                and {u.pk for u in latest.panel_present.all()} == {u.pk for u in present}
            )
            if same:
                raise Conflict(
                    "This decision is already recorded. Change something, with a reason, "
                    "to record a new entry.",
                    code="CONFLICT",
                )
            if not reason:
                raise ValidationFailed(
                    "Say why the decision is changing.",
                    field_errors={"changeReason": ["The reason for the change is required."]},
                )
        row = InterviewDecision.objects.create(
            interview=interview,
            round_no=interview.round_no,
            decision=value,
            score=points,
            note=text or None,
            decided_by=ctx.user,
            change_reason=reason if latest is not None else "",
            supersedes=latest,
            created_by=ctx.actor,
        )
        row.panel_present.set(present)
        payload = {
            "application_id": str(application.pk),
            "interview_id": str(interview.pk),
            "round_no": interview.round_no,
            "decision": value,
            "score": float(points),
            "panel_present_count": len(present),
            "is_change": latest is not None,
        }
        if latest is not None:
            payload["before"] = {"decision": latest.decision, "score": float(latest.score)}
            payload["after"] = {"decision": value, "score": float(points)}
            payload["change_reason"] = reason
        record_event(
            event_type="interviews.decision.recorded",
            actor=ctx.actor,
            company=ctx.company,
            subject=row,
            request=request,
            source=ctx.source,
            payload=payload,
        )
    return row
