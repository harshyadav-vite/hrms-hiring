"""Reads for document checklists. ``job_checklist`` is what U22 snapshots into a request."""

from __future__ import annotations

from apps.documents.models import (
    OPEN_REQUEST_STATES,
    ChecklistTemplate,
    DocumentChecklist,
    DocumentRequest,
)


def empty_checklist_schema() -> dict:
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [],
    }


def job_checklist(job) -> DocumentChecklist | None:
    """The job's current checklist (its highest version), or ``None`` when none was saved."""
    return DocumentChecklist.objects.filter(job_post=job).order_by("-version_no").first()


def item_count(schema: dict | None) -> int:
    if not isinstance(schema, dict):
        return 0
    return sum(
        len(s.get("items") or []) for s in schema.get("sections") or [] if isinstance(s, dict)
    )


def has_requests(job) -> bool:
    """Has any candidate of this job been sent a document request? (From then on every save of
    the checklist is a new version, so requests keep the snapshot they were sent.)"""
    return DocumentRequest.objects.filter(application__job_post=job).exists()


def templates_for(company):
    return ChecklistTemplate.objects.filter(company=company).order_by("name")


def get_template(company, template_id) -> ChecklistTemplate | None:
    return ChecklistTemplate.objects.filter(company=company, pk=template_id).first()


# --- requests (U22) ---


def open_request(application_id) -> DocumentRequest | None:
    """The application's open request (``sent``, ``submitted`` or ``sent_back``), if any. U25 uses
    it to lock decision changes (H11)."""
    return DocumentRequest.objects.filter(
        application_id=application_id, state__in=OPEN_REQUEST_STATES
    ).first()


def request_is_verified(application_id) -> bool:
    """Is the application's document set fully verified? (U27's offer gate.)"""
    return DocumentRequest.objects.filter(application_id=application_id, state="verified").exists()


def current_request(application_id) -> DocumentRequest | None:
    """The open request, else the newest verified one; ``None`` after a cancel or before any."""
    return (
        DocumentRequest.objects.filter(application_id=application_id)
        .exclude(state="cancelled")
        .order_by("-created_at", "-id")
        .first()
    )
