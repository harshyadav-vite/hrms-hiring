"""Blacklist lookups (CONTRACTS 5.4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db.models import Count, Q, QuerySet

from apps.blacklist.models import BlacklistEntry
from core.errors import NotFound, ValidationFailed
from core.filters import (
    DateRangeFilter,
    EnumFilter,
    Filter,
    FilterSpec,
    RelationFilter,
)
from core.normalize import email_hash, phone_hash


def is_blocked(*, email: str | None = None, phone: str | None = None) -> bool:
    """True when an *active* entry matches the email or the phone, in **any** company (K01).

    The email is normalised first (K02: case, ``+tag``, Gmail dots), the phone to E.164 (K03:
    ``9876543210``, ``+91 98765 43210`` and ``09876543210`` are the same number). A phone that can't
    be read as a number matches nothing (validation of the phone is the caller's job).
    """
    query = Q(pk__in=[])
    if email and email.strip():
        query |= Q(email_hash=email_hash(email))
    if phone and phone.strip():
        try:
            query |= Q(phone_hash=phone_hash(phone))
        except ValidationFailed:
            pass
    return BlacklistEntry.objects.filter(query, removed_at__isnull=True).exists()


# --- the screens (U19): list, filters, payloads, open applications ----------------------------

REASON_LABELS = dict(BlacklistEntry.REASON_CHOICES)


@dataclass
class ActiveFilter(Filter):
    """``?active=true`` (not removed) / ``?active=false`` (removed)."""

    def apply(self, qs, name, params):
        raw = (params.get(name) or "").strip().lower()
        if not raw:
            return qs
        if raw not in {"true", "false"}:
            raise ValidationFailed(
                "Use true or false.", field_errors={name: ["Use true or false."]}
            )
        return qs.filter(removed_at__isnull=(raw == "true"))


@dataclass
class CompanyFilter(Filter):
    """``?addedInCompany=<id or slug>,...``: the screen lists the user's own companies by slug;
    tests and other callers may use the id."""

    def apply(self, qs, name, params):
        raw = (params.get(name) or "").strip()
        if not raw:
            return qs
        ids, slugs = [], []
        for part in [p.strip() for p in raw.split(",") if p.strip()][:20]:
            try:
                ids.append(uuid.UUID(part))
            except ValueError:
                slugs.append(part[:64])
        return qs.filter(Q(added_in_company_id__in=ids) | Q(added_in_company__slug__in=slugs))


FILTER_SPEC = FilterSpec(
    fields={
        "id": RelationFilter("id"),  # the notification link opens one entry
        "active": ActiveFilter("removed_at"),
        "reason": EnumFilter("reason", choices=tuple(REASON_LABELS)),
        "addedAt": DateRangeFilter("created_at"),
        "addedInCompany": CompanyFilter("added_in_company_id"),
    },
    # The masked copies and the note only: the hashes are never searchable.
    search=["email_masked", "phone_masked", "note"],
    sort={
        "addedAt": "created_at",
        "removedAt": "removed_at",
        "reason": "reason",
        "emailMasked": "email_masked",
        "phoneMasked": "phone_masked",
    },
    default_sort="-created_at",
)


def entries() -> QuerySet[BlacklistEntry]:
    """Every entry, removed ones included. Entries are global (K01); the management API is mounted
    per company only for its permission (AS-10), so nothing here is company-scoped."""
    return BlacklistEntry.objects.select_related("added_in_company", "added_by", "removed_by")


def get_entry(entry_id) -> BlacklistEntry:
    try:
        found = entries().filter(pk=entry_id).first()
    except (ValueError, TypeError, ValidationError):
        found = None
    if found is None:
        raise NotFound("We could not find that blacklist entry.")
    return found


def _person(user) -> dict | None:
    return {"id": str(user.pk), "name": user.full_name} if user is not None else None


def to_payload(entry: BlacklistEntry) -> dict:
    """Wire shape of one entry. Masked values only: the hashes never leave the server."""
    company = entry.added_in_company
    return {
        "id": str(entry.pk),
        "email_masked": entry.email_masked,
        "phone_masked": entry.phone_masked,
        "reason": entry.reason,
        "reason_label": REASON_LABELS.get(entry.reason, entry.reason),
        "note": entry.note,
        "added_in_company": {"id": str(company.pk), "name": company.name},
        "added_by": _person(entry.added_by),
        "added_at": entry.created_at,
        "removed_at": entry.removed_at,
        "removed_by": _person(entry.removed_by),
        "remove_reason": entry.remove_reason,
        "active": entry.removed_at is None,
    }


def hashes_of_application(application) -> tuple[str | None, str | None]:
    """The keyed hashes of the candidate's email and phone (None for a missing phone)."""
    candidate = application.candidate
    return candidate.email_hash or None, candidate.phone_hash or None


def matched_by_payload(entry: BlacklistEntry, application) -> dict:
    """Which of the candidate's contacts this entry matches, by hash (never sent to the browser)."""
    email_h, phone_h = hashes_of_application(application)
    return {
        "email": bool(email_h and entry.email_hash == email_h),
        "phone": bool(phone_h and entry.phone_hash == phone_h),
    }


def matching_application(qs: QuerySet[BlacklistEntry], application) -> QuerySet[BlacklistEntry]:
    """Entries that match the application's candidate by email or phone hash."""
    email_h, phone_h = hashes_of_application(application)
    query = Q(pk__in=[])
    if email_h:
        query |= Q(email_hash=email_h)
    if phone_h:
        query |= Q(phone_hash=phone_h)
    return qs.filter(query)


def open_applications_of(entry: BlacklistEntry) -> QuerySet:
    """Open applications, in every company, of the candidate(s) that this entry matches."""
    from apps.applications.models import Application

    query = Q(pk__in=[])
    if entry.email_hash:
        query |= Q(candidate__email_hash=entry.email_hash)
    if entry.phone_hash:
        query |= Q(candidate__phone_hash=entry.phone_hash)
    return Application.objects.filter(query, is_open=True)


def open_application_counts(entry: BlacklistEntry) -> dict:
    """``{company_id: count}`` of open applications of the matched candidate(s)."""
    rows = (
        open_applications_of(entry)
        .order_by()
        .values("company_id")
        .annotate(n=Count("pk"))
        .values_list("company_id", "n")
    )
    return dict(rows)


def open_applications_payload(entry: BlacklistEntry, ctx) -> dict:
    """What HR sees for an entry: the open applications they may open in *this* company, and only a
    number for every other company. A removed entry has none (it no longer blocks anyone)."""
    from apps.applications.scoping import visible_applications
    from apps.applications.selectors import Viewer

    if entry.removed_at is not None:
        return {"results": [], "other_company_count": 0}
    mine = open_applications_of(entry).filter(company_id=ctx.company.pk)
    visible = (
        visible_applications(ctx, need="applications.read")
        .filter(pk__in=mine.values("pk"))
        .select_related("job_post", "company")
        .order_by("-submitted_at", "-pk")
    )
    viewer = Viewer(ctx)
    results = [
        {
            "application_id": str(a.pk),
            "number": a.number,
            "job_title": a.job_post.title,
            "stage_label": viewer.stage_label(a.stage),
            "submitted_at": a.submitted_at,
            "company_slug": a.company.slug,
        }
        for a in visible
    ]
    other = open_applications_of(entry).exclude(company_id=ctx.company.pk).count()
    return {"results": results, "other_company_count": other}
