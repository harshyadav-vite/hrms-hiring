"""Enter and correct a candidate's physical-test score (plan "Interview day: the physical test",
H05, H09, H10; brief U26).

Rules in one place:

* One test per application (H05): the first result starts the chain and **locks the test-set
  version** it was entered against (later test-set edits make the next version, plan Tab 3). A
  correction is a new row that ``supersedes`` the latest one and keeps the version used.
* ``marks`` is 0..max marks of that version with at most one decimal; a candidate who did not attend
  has no marks; ``set_label`` is one of the version's paper labels (``validate_marks`` is U14's).
* Sending the values that are already recorded again is a 409 ``CONFLICT`` (nothing is written);
  sending different values for a candidate who has a result needs ``correction_reason`` (400
  without it). ``expected_revision`` (the number of rows in the chain the screen saw) turns a lost
  update into 409 ``STALE_WRITE``.
* Every entry holds the job row lock (U14 does too for test-set edits), so a score and a test-set
  change cannot interleave. The grid applies each row in its own savepoint under one lock.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.db import transaction

from apps.applications.models import Application
from apps.applications.scoping import get_application_for, visible_applications
from apps.assessments import selectors
from apps.assessments.models import Assessment, AssessmentResult
from apps.assessments.services import validate_marks
from apps.jobs.models import JobPost
from apps.jobs.scoping import job_permissions
from core.errors import (
    Conflict,
    DomainError,
    Forbidden,
    StaleWrite,
    StateNotAllowed,
    ValidationFailed,
)
from core.events import record_event

SCORE_KEY = "assessments.score"
HR_ADMIN_KEY = "applications.restore"  # held by the HR admin only (AS-224, L6)
REMARK_MAX = 1000
REASON_MAX = 1000
MAX_GRID_ROWS = 300
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class Entry:
    """What a screen sends for one candidate (already shaped by a serializer)."""

    attended: bool
    marks: Any
    set_label: str = ""
    remark: str = ""
    correction_reason: str = ""
    expected_revision: int | None = None


def _text(raw: Any, *, limit: int, field: str) -> str:
    text = _CONTROLS.sub("", str(raw or "")).replace("\r\n", "\n").strip()
    if len(text) > limit:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={field: [f"Use {limit:,} characters or fewer."]},
        )
    return text


def _label(assessment: Assessment, raw: Any, *, needed: bool) -> str:
    """The canonical paper label (the test set's own spelling), or ``""`` for no label."""
    given = re.sub(r"\s+", " ", str(raw or "")).strip()
    papers = {p.casefold(): p for p in selectors.paper_labels(assessment)}
    if not given:
        if needed and papers:
            raise ValidationFailed(
                "Please correct the highlighted fields.",
                field_errors={"setLabel": ["Choose the test set the candidate used."]},
            )
        return ""
    found = papers.get(given.casefold())
    if found is None:
        message = (
            "Choose one of the test set's papers."
            if papers
            else "This test set has no papers to choose from."
        )
        raise ValidationFailed(
            "Please correct the highlighted fields.", field_errors={"setLabel": [message]}
        )
    return found


def _clean(assessment: Assessment, entry: Entry) -> tuple[Decimal | None, str, str]:
    """Validate everything, collecting every field error into one ``ValidationFailed``."""
    errors: dict[str, list[str]] = {}
    marks: Decimal | None = None
    label = remark = ""
    try:
        marks = validate_marks(assessment, entry.marks, attended=entry.attended)
        if entry.attended and marks is None:
            errors["marks"] = ["Enter the marks."]
    except ValidationFailed as exc:
        errors.update(exc.field_errors or {})
    try:
        label = _label(assessment, entry.set_label, needed=entry.attended and marks is not None)
    except ValidationFailed as exc:
        errors.update(exc.field_errors or {})
    try:
        remark = _text(entry.remark, limit=REMARK_MAX, field="remark")
    except ValidationFailed as exc:
        errors.update(exc.field_errors or {})
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return marks, label, remark


def _same(latest: AssessmentResult, marks: Decimal | None, label: str, remark: str, attended: bool):
    return (
        latest.attended == attended
        and latest.marks == marks
        and latest.set_label == label
        and latest.remark == remark
    )


def _snapshot(row: AssessmentResult) -> dict[str, Any]:
    """What the event log keeps. The free-text remark stays out of it (it can hold personal
    remarks about a candidate); only the fact that it changed is recorded."""
    return {
        "attended": row.attended,
        "marks": None if row.marks is None else str(row.marks),
        "set_label": row.set_label,
        "has_remark": bool(row.remark),
    }


def apply_entry(
    ctx, job: JobPost, application, entry: Entry, *, request=None
) -> tuple[AssessmentResult, bool]:
    """Record or correct one candidate's result. ``job`` must be locked by the caller, inside
    ``atomic()``. Returns ``(row, corrected)``."""
    keys = job_permissions(ctx, job)
    if SCORE_KEY not in keys:
        raise Forbidden("You do not have permission to enter scores on this job.")
    # Re-read under a row lock (the job lock is held): a move or reject that committed after the
    # caller loaded the application must be seen by the open/closed checks below.
    application = Application.objects.select_for_update().get(pk=application.pk)
    latest = selectors.latest_result_row(application.pk)
    if latest is None:
        current = selectors.current_assessment(job)
        if current is None:
            raise StateNotAllowed("Set the maximum marks in the test set first.")
        if not application.is_open:
            raise StateNotAllowed("A score can only be entered for an open application.")
        assessment = current
    else:
        assessment = latest.assessment
    marks, label, remark = _clean(assessment, entry)

    if latest is not None:
        revision = selectors.revision_of(latest)
        if entry.expected_revision is not None and entry.expected_revision != revision:
            raise StaleWrite("Someone else changed this score. Reload and try again.")
        if _same(latest, marks, label, remark, entry.attended):
            raise Conflict("This score is already recorded.")
        if not application.is_open and HR_ADMIN_KEY not in keys:
            raise Forbidden("Only an HR admin can correct the score of a closed application.")
        reason = _text(entry.correction_reason, limit=REASON_MAX, field="correctionReason")
        if not reason:
            raise ValidationFailed(
                "Please correct the highlighted fields.",
                field_errors={"correctionReason": ["Give a reason for the correction."]},
            )
    else:
        reason = ""

    if not assessment.locked:  # the first score pins the version it was entered against
        assessment.locked = True
        assessment.updated_by = ctx.actor
        assessment.save(update_fields=["locked", "updated_by", "updated_at"])
    row = AssessmentResult.objects.create(
        application=application,
        assessment=assessment,
        attended=entry.attended,
        marks=marks,
        set_label=label,
        remark=remark,
        entered_by=ctx.actor,
        created_by=ctx.actor,
        updated_by=ctx.actor,
        correction_reason=reason,
        supersedes=latest,
    )
    payload: dict[str, Any] = {
        "number": application.number,
        "version_no": assessment.version_no,
        "max_marks": str(assessment.max_marks),
        **_snapshot(row),
    }
    if latest is not None:
        before = _snapshot(latest)
        after = _snapshot(row)
        payload["before"] = {k: v for k, v in before.items() if after[k] != v}
        payload["after"] = {k: v for k, v in after.items() if before[k] != v}
        payload["reason"] = reason
        payload["remark_changed"] = latest.remark != row.remark
    record_event(
        event_type="assessments.result.corrected"
        if latest is not None
        else "assessments.result.recorded",
        actor=ctx.actor,
        company=ctx.company,
        subject=application,
        request=request,
        source=ctx.source,
        payload=payload,
    )
    return row, latest is not None


def record_result(
    ctx, application_id, entry: Entry, *, request=None
) -> tuple[AssessmentResult, bool]:
    """One candidate, from the applicant tab. 404 when the application is not the caller's to
    score (other company, outside scope), 403 without ``assessments.score`` on its job."""
    application = get_application_for(ctx, application_id, need=SCORE_KEY)
    with transaction.atomic():
        job = JobPost.objects.select_for_update().get(pk=application.job_post_id)
        return apply_entry(ctx, job, application, entry, request=request)


def _failure(exc: DomainError) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "code": exc.code, "detail": exc.detail}
    if exc.field_errors:
        out["fieldErrors"] = exc.field_errors
    return out


def record_grid(ctx, batch, rows: list[tuple[str, Entry]], *, request=None) -> dict[str, Any]:
    """The day sheet: each ``(application_id, entry)`` in its own savepoint under one job lock.
    Returns a ``BulkResult`` (CONTRACTS section 3) whose items may carry ``fieldErrors``."""
    if len(rows) > MAX_GRID_ROWS:
        raise ValidationFailed(
            f"Save at most {MAX_GRID_ROWS} rows at a time.", code="TOO_MANY_ROWS"
        )
    in_batch = set(selectors.batch_application_ids(batch))
    scorable = {
        str(a.pk): a for a in visible_applications(ctx, need=SCORE_KEY).filter(pk__in=in_batch)
    }
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    with transaction.atomic():
        job = JobPost.objects.select_for_update().get(pk=batch.job_post_id)
        for application_id, entry in rows:
            key = str(application_id)
            item: dict[str, Any] = {"id": key}
            application = scorable.get(key)
            if application is None:
                item.update({"ok": False, "code": "NOT_FOUND", "detail": "Candidate not found."})
            elif key in seen:
                item.update(
                    {"ok": False, "code": "VALIDATION_ERROR", "detail": "Listed more than once."}
                )
            else:
                seen.add(key)
                try:
                    with transaction.atomic():
                        apply_entry(ctx, job, application, entry, request=request)
                    item["ok"] = True
                except DomainError as exc:
                    item.update(_failure(exc))
            results.append(item)
    succeeded = sum(1 for r in results if r["ok"])
    return {"succeeded": succeeded, "failed": len(results) - succeeded, "results": results}
