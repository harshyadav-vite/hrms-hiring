"""Deactivate and reactivate a company (technical admin, admin area).

Deactivation is soft and reversible; nothing is ever deleted and the slug never changes.

* Refused (409 ``COMPANY_HAS_PUBLISHED_JOBS``, the jobs are listed) while any job post is
  *published*; paused, closed and draft posts do not block.
* An inactive company disappears from the company switcher (``me``), its company routes answer 404
  (``core.tenancy.get_active_company``), its careers site and logo answer 404, and its browser
  origins leave the public CORS list. Members keep their accounts and memberships.
* Candidate status links keep working: ``application_for_status_token`` never looks at the
  company's status.
* Reactivation brings everything back as it was.

A repeat is 409 ``STATE_NOT_ALLOWED`` (nothing changes, no second event).
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.companies.models import Company
from core.errors import Forbidden, NotFound, StateNotAllowed
from core.events import record_event
from core.middleware import clear_public_origins_cache

MAX_JOBS_LISTED = 20


def _locked(company_id) -> Company:
    try:
        company = Company.objects.select_for_update().filter(pk=company_id).first()
    except (ValueError, TypeError):
        company = None
    if company is None:
        raise NotFound("We could not find that company.")
    return company


def published_jobs(company: Company) -> list:
    from apps.jobs.models import JobPost

    return list(
        JobPost.objects.filter(company=company, state=JobPost.STATE_PUBLISHED)
        .order_by("title")
        .values_list("title", flat=True)[: MAX_JOBS_LISTED + 1]
    )


def _require_technical_admin(actor) -> None:
    # The view already refuses; the service does not trust it (same as create_company).
    if not getattr(actor, "is_technical_admin", False):
        raise Forbidden("Only a technical administrator can change a company's status.")


def deactivate_company(*, company_id, actor, reason: str, request=None) -> Company:
    _require_technical_admin(actor)
    reason = (reason or "").strip()[:500]
    with transaction.atomic():
        company = _locked(company_id)
        if company.status != Company.STATUS_ACTIVE:
            raise StateNotAllowed("This company is already inactive.")
        titles = published_jobs(company)
        if titles:
            shown = titles[:MAX_JOBS_LISTED]
            more = len(titles) - len(shown)
            listing = "; ".join(f'"{t}"' for t in shown) + ("; and more" if more else "")
            raise StateNotAllowed(
                f"Close the published jobs first ({listing}). Paused jobs do not block this.",
                code="COMPANY_HAS_PUBLISHED_JOBS",
                field_errors={"jobs": shown},
            )
        company.status = Company.STATUS_INACTIVE
        company.deactivated_at, company.deactivated_by = timezone.now(), actor
        company.deactivation_reason = reason
        company.updated_by = actor
        company.save()
        record_event(
            event_type="companies.company.deactivated",
            actor=actor,
            company=company,
            subject=company,
            request=request,
            payload={
                "reason": reason,
                "before": {"status": Company.STATUS_ACTIVE},
                "after": {"status": Company.STATUS_INACTIVE},
            },
        )
        transaction.on_commit(clear_public_origins_cache)
        return company


def reactivate_company(*, company_id, actor, request=None) -> Company:
    _require_technical_admin(actor)
    with transaction.atomic():
        company = _locked(company_id)
        if company.status == Company.STATUS_ACTIVE:
            raise StateNotAllowed("This company is already active.")
        previous_reason = company.deactivation_reason
        company.status = Company.STATUS_ACTIVE
        company.deactivated_at = company.deactivated_by = None
        company.deactivation_reason = ""
        company.updated_by = actor
        company.save()
        record_event(
            event_type="companies.company.reactivated",
            actor=actor,
            company=company,
            subject=company,
            request=request,
            payload={
                "was_deactivated_because": previous_reason,
                "before": {"status": Company.STATUS_INACTIVE},
                "after": {"status": Company.STATUS_ACTIVE},
            },
        )
        transaction.on_commit(clear_public_origins_cache)
        return company
