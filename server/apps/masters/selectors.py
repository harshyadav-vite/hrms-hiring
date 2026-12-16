"""Reads for the master lists. Every query is scoped to one company (CONTRACTS section 5.3)."""

from __future__ import annotations

from django.db.models import Count, QuerySet

from apps.masters.kinds import Kind
from apps.masters.models import (
    CANDIDATE_REASON_CATEGORIES,
    Department,
    EmploymentType,
    Location,
    ReasonOption,
    RejectionReason,
)
from core.filters import EnumFilter, FilterSpec

STATUSES = ("active", "inactive")


def filter_spec_for(kind: Kind) -> FilterSpec:
    sort = {kind.label_field: kind.label_field, "createdAt": "created_at", "status": "status"}
    if kind.has_code:
        sort["code"] = "code"
    fields = {"status": EnumFilter("status", choices=STATUSES)}
    search = list(kind.search_paths)
    for extra in kind.extra_fields:
        sort[extra.name] = extra.name
        if extra.type == "choice":  # e.g. ?category=offer_decline,offer_withdraw
            fields[extra.name] = EnumFilter(extra.name, choices=extra.choice_values)
        elif extra.type == "text":
            search.append(extra.name)
    return FilterSpec(
        fields=fields,
        search=search,
        sort=sort,
        default_sort=",".join(kind.default_ordering),
    )


def scoped(kind: Kind, company) -> QuerySet:
    qs = kind.model.objects.filter(company=company)
    if kind.children is not None:
        qs = qs.annotate(item_count=Count("items"))
    return qs


def get_row(kind: Kind, company, row_id):
    from core.errors import NotFound

    obj = scoped(kind, company).filter(pk=row_id).first()
    if obj is None:
        raise NotFound("We could not find that record.")
    return obj


def to_payload(kind: Kind, obj) -> dict:
    payload = {
        "id": str(obj.pk),
        kind.label_field: getattr(obj, kind.label_field),
        "status": obj.status,
        "deactivated_at": obj.deactivated_at,
        "deactivation_reason": obj.deactivation_reason,
        "created_at": obj.created_at,
        "updated_at": obj.updated_at,
    }
    if kind.has_code:
        payload["code"] = obj.code
    for extra in kind.extra_fields:
        payload[extra.name] = getattr(obj, extra.name)
    if kind.children is not None:
        count = getattr(obj, "item_count", None)
        if count is None:
            count = kind.children.model.objects.filter(**{kind.children.fk: obj}).count()
        payload["item_count"] = count
    return payload


# Pickers elsewhere (requisitions, jobs, imports) only offer active rows.


def active_departments(company) -> QuerySet:
    return Department.objects.filter(company=company, status="active").order_by("name")


def active_locations(company) -> QuerySet:
    return Location.objects.filter(company=company, status="active").order_by("name")


def active_employment_types(company) -> QuerySet:
    return EmploymentType.objects.filter(company=company, status="active").order_by("name")


def active_rejection_reasons(company) -> QuerySet:
    return RejectionReason.objects.filter(company=company, status="active").order_by("label")


# --- reason lists for consumers (U54) ---------------------------------------------------------


def reason_source(company, category: str, text: str) -> str:
    """``"list"`` when ``text`` is (ignoring case and extra spaces) the label of an active option of
    this company and category, else ``"other"``. Worked out on the server from the stored text, so
    the event can be trusted whatever the client sent. Never raises on odd input."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned or len(cleaned) > 200:
        return "other"
    found = ReasonOption.objects.filter(
        company=company, category=category, status="active", label__iexact=cleaned
    ).exists()
    return "list" if found else "other"


def public_reason_options(company) -> dict[str, list[str]]:
    """The labels a candidate may be offered on public pages: active options of the candidate
    categories only (``CANDIDATE_REASON_CATEGORIES``), labels as text, no ids. Every candidate
    category is present (possibly empty) so the page can tell "no list" from "not loaded"."""
    result: dict[str, list[str]] = {category: [] for category in CANDIDATE_REASON_CATEGORIES}
    rows = (
        ReasonOption.objects.filter(
            company=company, status="active", category__in=CANDIDATE_REASON_CATEGORIES
        )
        .order_by("category", "position", "label")
        .values_list("category", "label")
    )
    for category, label in rows:
        result[category].append(label)
    return result


# --- skills used on jobs that are not in the list yet -----------------------------------------

UNLISTED_SKILLS_MAX = 500
UNLISTED_JOBS_MAX = 5000  # newest jobs read per request; older ones are skipped (truncated)


def unlisted_skills(company) -> dict:
    """Skill texts on this company's jobs (any state except archived) with no *active* skill of
    that name (ignoring case and extra spaces). A skill that exists but is switched off counts
    as unlisted. Most-used first, then by name; at most ``UNLISTED_SKILLS_MAX`` names. Reads at
    most the ``UNLISTED_JOBS_MAX`` most recently updated jobs that have any skills; either cap
    being hit sets ``truncated``.
    """
    from apps.jobs.models import JobPost
    from apps.masters.models import Skill

    listed = {
        n.lower()
        for n in Skill.objects.filter(company=company, status="active").values_list(
            "name", flat=True
        )
    }
    found: dict[str, dict] = {}
    rows = list(
        JobPost.objects.filter(company=company)
        .exclude(state=JobPost.STATE_ARCHIVED)
        .exclude(skills=[])
        .order_by("-updated_at")
        .values_list("skills", "updated_at")[: UNLISTED_JOBS_MAX + 1]
    )
    jobs_capped = len(rows) > UNLISTED_JOBS_MAX
    for skills, updated_at in rows[:UNLISTED_JOBS_MAX]:
        if not isinstance(skills, list):
            continue
        used_here: set[str] = set()
        for raw in skills:
            if not isinstance(raw, str):
                continue
            name = " ".join(raw.split())
            key = name.lower()
            if not name or key in listed or key in used_here:
                continue
            used_here.add(key)
            entry = found.setdefault(key, {"name": name, "jobs": 0, "last_used_at": updated_at})
            entry["jobs"] += 1
            if updated_at > entry["last_used_at"]:  # show the spelling used most recently
                entry["last_used_at"], entry["name"] = updated_at, name
    ordered = sorted(found.values(), key=lambda e: (-e["jobs"], e["name"].lower()))
    results = [
        {"name": e["name"], "jobs": e["jobs"], "last_used_at": e["last_used_at"]}
        for e in ordered[:UNLISTED_SKILLS_MAX]
    ]
    return {
        "count": len(ordered),
        "truncated": jobs_capped or len(ordered) > UNLISTED_SKILLS_MAX,
        "results": results,
    }
