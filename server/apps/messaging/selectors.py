"""Read side of messaging: templates here, send log and (i) history in ``history``.

Hand-built dicts in wire shape. ``recent_sends`` is the function other units import.
"""

from __future__ import annotations

from apps.messaging.history import recent_sends  # noqa: F401 - the name other units import
from apps.messaging.merge_fields import CANDIDATE_TYPES, TYPE_LABELS, merge_fields_payload
from apps.messaging.models import EmailTemplate
from apps.messaging.seeds import SEEDS
from core.errors import NotFound


def _user_name(user) -> str:
    return (user.full_name or user.email) if user is not None else "System"


def template_summary(email_type: str, row: EmailTemplate | None) -> dict:
    """One line of the template list. ``row`` is the active version (None = built-in wording)."""
    return {
        "email_type": email_type,
        "label": TYPE_LABELS[email_type],
        "version": row.version if row else None,
        "subject": row.subject if row else "",
        "customised": row is not None,
        "updated_at": row.updated_at if row else None,
        "updated_by": _user_name(row.updated_by) if row and row.updated_by_id else None,
    }


def list_templates(company) -> list[dict]:
    active = {
        r.email_type: r
        for r in EmailTemplate.objects.filter(company=company, active=True).select_related(
            "updated_by"
        )
    }
    return [template_summary(t, active.get(t)) for t in CANDIDATE_TYPES]


def version_payload(row: EmailTemplate) -> dict:
    return {
        "version": row.version,
        "subject": row.subject,
        "body_html": row.body_html,
        "active": row.active,
        "saved_at": row.created_at,
        "saved_by": _user_name(row.created_by) if row.created_by_id else "System",
    }


def get_template(company, email_type: str, *, max_versions: int = 50) -> dict:
    """The active template with its merge fields and the version list (newest first)."""
    if email_type not in CANDIDATE_TYPES:
        raise NotFound("There is no editable email template of that type.")
    rows = list(
        EmailTemplate.objects.filter(company=company, email_type=email_type)
        .select_related("created_by", "updated_by")
        .order_by("-version")[:max_versions]
    )
    active = next((r for r in rows if r.active), None)
    seed_subject, seed_body = SEEDS[email_type]  # nothing saved yet: start from the draft wording
    return {
        **template_summary(email_type, active),
        "subject": active.subject if active else seed_subject,
        "body_html": active.body_html if active else seed_body,
        "merge_fields": merge_fields_payload(email_type),
        "versions": [version_payload(r) for r in rows],
    }
