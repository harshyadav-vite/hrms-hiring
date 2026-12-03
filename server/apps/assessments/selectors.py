"""Reads of a job's test set (plan "Tab 3 - Test set").

The test set is staff-only. Nothing here is ever called from a public view; a test greps for it.
The answer key is only included in a payload when the caller says the viewer may see it (the key
``assessments.answer_key.view`` on this job): for everyone else it is absent, not null.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from apps.assessments.models import Assessment, AssessmentFile, AssessmentResult
from core.base_models import json_safe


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
