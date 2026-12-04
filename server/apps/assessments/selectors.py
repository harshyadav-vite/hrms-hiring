"""Reads of a job's test set (plan "Tab 3 - Test set").

The test set is staff-only. Nothing here is ever called from a public view; a test greps for it.
The answer key is only included in a payload when the caller says the viewer may see it (the key
``assessments.answer_key.view`` on this job): for everyone else it is absent, not null.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError

from apps.assessments.models import Assessment, AssessmentFile, AssessmentResult
from apps.interviews.models import Interview, InterviewBatch
from apps.jobs.scoping import job_permissions, visible_jobs
from core.base_models import json_safe
from core.errors import Forbidden, NotFound


def marks_out(value: Decimal | None) -> float | None:
    """Scores and marks go on the wire as JSON numbers with at most one decimal (H10)."""
    return None if value is None else float(value)


def current_assessment(job) -> Assessment | None:
    """The latest version of the job's test set (the one new scores are entered against)."""
    return Assessment.objects.filter(job_post=job).order_by("-version_no").first()


def has_scores(assessment: Assessment) -> bool:
    """Has any mark (or absence) been recorded against this version? Then it must not change."""
    return assessment.locked or AssessmentResult.objects.filter(assessment=assessment).exists()


def file_payload(item: AssessmentFile) -> dict[str, Any]:
    document = item.document
    return {
        "id": str(item.pk),
        "label": item.label,
        "kind": item.kind,
        "documentId": str(document.pk),
        "fileName": document.original_filename,
        "sizeBytes": document.size_bytes,
        "uploadedAt": json_safe(item.created_at),
    }


def assessment_payload(
    assessment: Assessment, *, can_view_answer_key: bool, can_manage: bool
) -> dict[str, Any]:
    files = list(assessment.files.select_related("document").order_by("created_at", "id"))
    payload: dict[str, Any] = {
        "exists": True,
        "id": str(assessment.pk),
        "jobId": str(assessment.job_post_id),
        "versionNo": assessment.version_no,
        "maxMarks": marks_out(assessment.max_marks),
        "passMarks": marks_out(assessment.pass_marks),
        "instructions": assessment.instructions,
        "scored": has_scores(assessment),
        "papers": [file_payload(f) for f in files if f.kind == "paper"],
        "updatedAt": json_safe(assessment.updated_at),
        "versions": [
            {
                "versionNo": v.version_no,
                "maxMarks": marks_out(v.max_marks),
                "passMarks": marks_out(v.pass_marks),
                "createdAt": json_safe(v.created_at),
            }
            for v in Assessment.objects.filter(job_post_id=assessment.job_post_id).order_by(
                "-version_no"
            )
        ],
        "canManage": can_manage,
        "canViewAnswerKey": can_view_answer_key,
    }
    if can_view_answer_key:
        key = next((f for f in files if f.kind == "answer_key"), None)
        payload["answerKey"] = file_payload(key) if key else None
    return payload


def empty_payload(job, *, can_view_answer_key: bool, can_manage: bool) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "exists": False,
        "id": None,
        "jobId": str(job.pk),
        "versionNo": 0,
        "maxMarks": None,
        "passMarks": None,
        "instructions": "",
        "scored": False,
        "papers": [],
        "updatedAt": None,
        "versions": [],
        "canManage": can_manage,
        "canViewAnswerKey": can_view_answer_key,
    }
    if can_view_answer_key:
        payload["answerKey"] = None
    return payload


def job_assessment_payload(job, *, perms: frozenset[str]) -> dict[str, Any]:
    """The tab-3 payload for ``job`` as seen by someone holding ``perms`` on it."""
    can_key = "assessments.answer_key.view" in perms
    can_manage = "assessments.manage" in perms
    assessment = current_assessment(job)
    if assessment is None:
        return empty_payload(job, can_view_answer_key=can_key, can_manage=can_manage)
    return assessment_payload(assessment, can_view_answer_key=can_key, can_manage=can_manage)


# --- scores (U26) -------------------------------------------------------------------------------

VIEW_KEY = "assessments.view"
SCORE_KEY = "assessments.score"


def paper_labels(assessment: Assessment) -> list[str]:
    """The labels of the version's papers (Set A, Set B), oldest first."""
    return list(
        assessment.files.filter(kind="paper")
        .order_by("created_at", "id")
        .values_list("label", flat=True)
    )


def latest_result_row(application_id) -> AssessmentResult | None:
    """The row nobody supersedes: the result that counts."""
    return (
        AssessmentResult.objects.filter(application_id=application_id, superseded_by__isnull=True)
        .select_related("assessment", "entered_by")
        .order_by("-created_at", "-id")
        .first()
    )


def result_chain(application_id) -> list[AssessmentResult]:
    """Every row of the application's result chain, newest first (the history)."""
    return list(
        AssessmentResult.objects.filter(application_id=application_id)
        .select_related("assessment", "entered_by")
        .order_by("-created_at", "-id")
    )


def revision_of(row: AssessmentResult) -> int:
    """How many rows the application's chain has once ``row`` (its latest) is counted: 1 for the
    first entry. One chain per application (H05), so this is a count."""
    return AssessmentResult.objects.filter(application_id=row.application_id).count()


def _iso(value: dt.datetime | None) -> str | None:
    return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z") if value else None


def result_dict(row: AssessmentResult, *, revision: int | None = None) -> dict[str, Any]:
    """One result as the team sees it. Never used by a public view."""
    return {
        "id": str(row.pk),
        "attended": row.attended,
        "marks": marks_out(row.marks),
        "maxMarks": marks_out(row.assessment.max_marks),
        "passMarks": marks_out(row.assessment.pass_marks),
        "setLabel": row.set_label,
        "remark": row.remark,
        "enteredBy": row.entered_by.full_name,
        "enteredAt": _iso(row.created_at),
        "version": row.assessment.version_no,
        "correctionReason": row.correction_reason,
        "revision": revision if revision is not None else revision_of(row),
    }


def latest_result(application_id) -> dict[str, Any] | None:
    """The score that counts for an application (U25's packet and U27's hiring record read this).

    ``{marks, maxMarks, passMarks, setLabel, remark, enteredBy, enteredAt, version}`` plus
    ``attended``, ``correctionReason`` and ``revision``; ``None`` when nothing was entered.
    """
    row = latest_result_row(application_id)
    return None if row is None else result_dict(row)


def history_payload(application_id) -> list[dict[str, Any]]:
    chain = result_chain(application_id)
    total = len(chain)
    return [
        {**result_dict(row, revision=total - index), "isCurrent": index == 0}
        for index, row in enumerate(chain)
    ]


def tab_payload(application, perms: frozenset[str]) -> dict[str, Any]:
    """The applicant tab ``assessment``: the score against max/pass, and the history."""
    current = current_assessment(application.job_post)
    chain = history_payload(application.pk)
    return {
        "hasTestSet": current is not None,
        "maxMarks": marks_out(current.max_marks) if current else None,
        "passMarks": marks_out(current.pass_marks) if current else None,
        "versionNo": current.version_no if current else None,
        "setLabels": paper_labels(current) if current else [],
        "result": chain[0] if chain else None,
        "history": chain,
        "canScore": SCORE_KEY in perms,
    }


def summary_provider(application, ctx) -> dict[str, Any]:
    """``applicant_summary_fields`` provider ``assessment``: the latest score for team views, only
    for someone who holds ``assessments.view`` on that application's job (panel included)."""
    if VIEW_KEY not in job_permissions(ctx, application.job_post):
        return {}
    current = current_assessment(application.job_post)
    return {
        "result": latest_result(application.pk),
        "maxMarks": marks_out(current.max_marks) if current else None,
        "passMarks": marks_out(current.pass_marks) if current else None,
    }


# --- interview days -----------------------------------------------------------------------------


def get_batch_for(ctx, batch_id, *, need: str) -> InterviewBatch:
    """The interview day, if its job is visible to the caller and they hold ``need`` on it.
    Another company's day (or one outside the caller's scope) is ``NOT_FOUND``."""
    try:
        batch = (
            InterviewBatch.objects.select_related("job_post", "job_post__department")
            .filter(pk=batch_id, job_post__in=visible_jobs(ctx))
            .first()
        )
    except (ValueError, TypeError, ValidationError):
        batch = None
    if batch is None:
        raise NotFound("We could not find that interview day.")
    if need not in job_permissions(ctx, batch.job_post):
        raise Forbidden("You do not have permission to do that on this interview day.")
    return batch


def batch_interviews(batch: InterviewBatch):
    """The day's live interviews in slot order (cancelled ones are not on the day sheet)."""
    return (
        Interview.objects.filter(batch=batch)
        .exclude(state="cancelled")
        .select_related("application", "application__candidate", "application__job_post")
        .order_by("starts_at", "id")
    )


def batch_application_ids(batch: InterviewBatch) -> list:
    return list(batch_interviews(batch).values_list("application_id", flat=True))


def grid_payload(ctx, batch: InterviewBatch) -> dict[str, Any]:
    """The score grid of one interview day: a row per candidate in slot order."""
    from apps.applications.scoping import visible_applications
    from apps.interviews.emails import round_name

    job = batch.job_post
    perms = job_permissions(ctx, job)
    current = current_assessment(job)
    allowed = set(visible_applications(ctx, need=VIEW_KEY).values_list("pk", flat=True))
    rows = []
    for interview in batch_interviews(batch):
        application = interview.application
        if application.pk not in allowed:
            continue
        latest = latest_result_row(application.pk)
        rows.append(
            {
                "applicationId": str(application.pk),
                "number": application.number,
                "candidateName": application.candidate.full_name,
                "startsAt": _iso(interview.starts_at),
                "attendance": interview.attendance,
                "result": result_dict(latest) if latest else None,
            }
        )
    return {
        "batch": {
            "id": str(batch.pk),
            "jobId": str(job.pk),
            "jobTitle": job.title,
            "roundNo": batch.round_no,
            "roundName": round_name(job, batch.round_no),
            "date": batch.date.isoformat(),
        },
        "hasTestSet": current is not None,
        "maxMarks": marks_out(current.max_marks) if current else None,
        "passMarks": marks_out(current.pass_marks) if current else None,
        "versionNo": current.version_no if current else None,
        "setLabels": paper_labels(current) if current else [],
        "canScore": SCORE_KEY in perms,
        "rows": rows,
    }
