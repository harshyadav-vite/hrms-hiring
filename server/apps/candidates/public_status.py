"""The candidate status payload (CONTRACTS 8.2) and the section host.

``public_status_payload(application)`` lists every field by hand (CONTRACTS 6.2). What it returns::

    {
      "application": {"number", "jobTitle", "companyName", "companySlug", "submittedAt",
                      "status",          # a CANDIDATE_LABELS word, never the internal stage key
                      "canWithdraw",     # the application is open (not hired, rejected, withdrawn,
                                         #   offer declined)
                      "isClosed"},       # the opposite of open: the page shows only the outcome
      "timeline": [{"label", "at"}],     # StageMove rows through CANDIDATE_LABELS; consecutive
                                         #   duplicate labels are shown once (G08 dates)
      "sections": {"<id>": {...}},       # registered ``status_sections`` providers, by ``order``
      "reason_options": {"offer_decline": [str], "candidate_withdraw": [str],
                         "interview_cant_attend": [str]},
                                         # active labels of the candidate-facing reason lists
                                         #   (U54): text only, no ids, no staff categories
      "branding": {"primary", "accent", "headingFont", "bodyFont", "logoUrl"},
    }

Keys are written in snake_case here and become camelCase on the wire (the JSON renderer).

Section providers (``core.registries.status_sections.register(id, fn, order=N, fields=None)``)
get the ``Application`` and return a dict, or ``None`` to be left out. ``fields`` is an optional
allowlist of top-level keys: only those keys of the answer reach the page (use the provider's own
snake_case keys). Each runs inside its own savepoint:
one that raises is logged as ``status.section.failed`` and omitted, so one broken part never breaks
the page. A section whose payload contains an internal field (``assert_no_internal_fields`` keys) is
dropped the same way, so a provider slip cannot leak.
"""

from __future__ import annotations

import re
from typing import Any

import structlog
from django.db import transaction

from apps.applications.kernel import candidate_label
from apps.applications.models import Application, StageMove
from apps.candidates.selectors import public_branding
from apps.masters.selectors import public_reason_options
from core.registries import status_sections

log = structlog.get_logger("hrms.candidates.status")

# Keys a candidate must never see, lower-cased with separators removed. Production code may not
# import ``core.testing``; a test checks this set covers ``core.testing.asserts.INTERNAL_FIELDS``.
INTERNAL_FIELDS = frozenset(
    k.lower()
    for k in (
        "score scores marks maxMarks passMarks testSet assessment assessments answerKey paper "
        "papers decision decisions panel panelPresent note notes tags knockoutFlags salary "
        "negotiatedSalary budgetMin budgetMax requisition requisitionId stage subStage createdBy "
        "updatedBy verifiedBy "
        "decidedBy enteredBy releasedBy raisedBy hiringManager recruiters emailHash phoneHash "
        "statusTokenHash codeHash ip ipAddress userAgent internal "
        # who handled the application (a candidate sees what happens, never who did it)
        "interviewer interviewers interviewerId interviewerName recruiter recruiterId owner "
        "ownerId assignedTo assignedToId assignee actor actorId actorName user userId "
        "candidateId applicationId email phone"
        # contact and staff spellings a provider might use (U20 re-check)
        " emailAddress contactEmail personalEmail workEmail mail phoneNumber contactPhone mobile"
        " mobileNumber whatsapp interviewerEmail panelMembers panelists staff staffName reviewer"
        " reviewers reviewedBy approver approvedBy handledBy"
    ).split()
)


def _flat(key: str) -> str:
    """Lower-case with every non-alphanumeric removed: ``Email Address`` == ``email_address``."""
    return re.sub(r"[^0-9a-z]", "", key.lower())


def has_internal_fields(node: Any) -> bool:
    """True when any dict key (any casing) is one that must never reach a candidate."""
    if isinstance(node, dict):
        return any(
            _flat(str(k)) in INTERNAL_FIELDS or has_internal_fields(v) for k, v in node.items()
        )
    if isinstance(node, list):
        return any(has_internal_fields(v) for v in node)
    return False


def timeline_for(application: Application) -> list[dict]:
    """One entry per change of what the candidate sees, oldest first."""
    entries: list[dict] = []
    moves = StageMove.objects.filter(application=application).order_by("created_at", "id")
    for move in moves.values_list("to_stage", "created_at"):
        label = candidate_label(move[0])
        if entries and entries[-1]["label"] == label:
            continue  # screening -> shortlisted is "Under review" once
        entries.append({"label": label, "at": move[1]})
    return entries


def sections_for(application: Application) -> dict[str, Any]:
    sections: dict[str, Any] = {}
    for section_id, provider in status_sections.ordered():
        try:
            with transaction.atomic():  # a database error in one provider rolls back only it
                data = provider(application)
        except Exception:  # noqa: BLE001 - isolation is the point
            log.exception("status.section.failed", section=section_id)
            continue
        if data is None:
            continue
        allowed = status_sections.fields_of(section_id)
        if allowed is not None and isinstance(data, dict):
            data = {key: value for key, value in data.items() if key in allowed}
        if has_internal_fields(data):
            log.error("status.section.internal_fields", section=section_id)
            continue
        sections[section_id] = data
    return sections


def public_status_payload(application: Application) -> dict:
    job = application.job_post
    company = application.company
    return {
        "application": {
            "number": application.number,
            "job_title": job.title,
            "company_name": company.name,
            "company_slug": company.slug,
            "submitted_at": application.submitted_at,
            "status": candidate_label(application.stage),
            # an inactive company refuses candidate writes (AS-281): do not offer the button
            "can_withdraw": bool(application.is_open) and company.status == "active",
            "is_closed": not application.is_open,
        },
        "timeline": timeline_for(application),
        "sections": sections_for(application),
        "reason_options": public_reason_options(company),
        "branding": public_branding(company),
    }
