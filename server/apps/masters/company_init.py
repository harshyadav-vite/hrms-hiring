"""Masters for a new company: per master kind, start empty / copy from a company / standard set.

Registered as the ``masters`` company initialiser (``apps/masters/registrations.py``) and run by
``apps.companies.services.initialise.initialise_company``. Options slice::

    {"choices": [{"kind": "departments", "mode": "copy", "source": "vdtc"},
                 {"kind": "employment-types", "mode": "standard"}, ...]}

A kind that is not mentioned gets its default (``DEFAULT_MODES``): standard set for employment
types and rejection reasons, empty for everything else. Modes:

``empty``     nothing is created (the Excel import on the Masters screen stays available);
``copy``      the *active* rows of ``source`` become new rows owned by the new company: every plain
              column of the model is copied (so extra fields of a kind come along without a change
              here), a row that would clash with an existing one (same name or same code, ignoring
              case) is skipped, nothing is ever overwritten;
``standard``  the app's built-in list (``STANDARD_SETS``), existing names left alone.

Both modes are idempotent: a second run finds everything already there and creates nothing.
The generic copy works from the ``KINDS`` registry only, so a kind added there is copied too.
"""

from __future__ import annotations

from apps.companies.services.initialise import clean_mode, source_company
from apps.masters.kinds import DEFAULT_EMPLOYMENT_TYPES, KINDS, Kind
from apps.masters.models import RejectionReason
from apps.masters.services import seed_employment_types
from core.errors import ValidationFailed
from core.events import record_event

MODES = ("empty", "copy", "standard")
DEFAULT_MODES = {"employment-types": "standard", "rejection-reasons": "standard"}

STANDARD_REJECTION_REASONS = (
    "Does not meet the minimum qualification",
    "Not enough relevant experience",
    "Salary expectation is too high",
    "Did not clear the test",
    "Did not clear the interview",
    "Not available to join in time",
    "Incomplete or incorrect documents",
    "Position has been filled",
)

# Columns that belong to the row, not to its content: never copied.
_NOT_COPIED = frozenset(
    {
        "id",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "company",
        "status",
        "deactivated_at",
        "deactivated_by",
        "deactivation_reason",
    }
)


def standard_kinds() -> tuple[str, ...]:
    return ("employment-types", "rejection-reasons")


def clean_choices(options: dict) -> dict[str, dict]:
    """``{kind slug: {"mode", "source"?}}`` for every kind, defaults filled in, errors by index."""
    raw = options.get("choices", [])
    if not isinstance(raw, list):
        raise ValidationFailed(
            "Send the master choices as a list.",
            field_errors={"masters": ["Send the master choices as a list."]},
        )
    choices: dict[str, dict] = {}
    for index, item in enumerate(raw):
        field = f"masters.{index}"
        item = item if isinstance(item, dict) else {}
        slug = item.get("kind")
        if slug not in KINDS:
            raise ValidationFailed(
                "Choose a master list.", field_errors={f"{field}.kind": ["Choose a master list."]}
            )
        if slug in choices:
            raise ValidationFailed(
                "Each master list can be chosen once.",
                field_errors={f"{field}.kind": ["Each master list can be chosen once."]},
            )
        mode = clean_mode(item, field, MODES, DEFAULT_MODES.get(slug, "empty"))
        if mode == "standard" and slug not in standard_kinds():
            raise ValidationFailed(
                "This list has no standard set.",
                field_errors={f"{field}.mode": ["This list has no standard set."]},
            )
        choices[slug] = {"mode": mode, "source": item.get("source"), "index": index}
    return choices


def _natural_keys(kind: Kind, rows) -> tuple[set[str], set[str]]:
    """(labels lower-cased, codes) already in use: what a new row must not repeat."""
    labels, codes = set(), set()
    for row in rows:
        labels.add(str(getattr(row, kind.label_field)).strip().lower())
        if kind.has_code and row.code:
            codes.add(row.code.strip().upper())
    return labels, codes


def _clashes(kind: Kind, row, labels: set[str], codes: set[str]) -> bool:
    label = str(getattr(row, kind.label_field)).strip().lower()
    code = (getattr(row, "code", "") or "").strip().upper() if kind.has_code else ""
    if kind.slug == "departments":  # departments are unique by code only (names may repeat)
        return code in codes
    return label in labels or (bool(code) and code in codes)


def copyable_columns(kind: Kind) -> list[str]:
    """The plain columns of the kind's model that make up a row's content."""
    return [
        f.name
        for f in kind.model._meta.concrete_fields
        if f.name not in _NOT_COPIED and not f.is_relation
    ]


def copy_kind(kind: Kind, source, company, *, actor=None) -> dict:
    """Copy the active rows of ``source`` for one kind into ``company``; returns the counts."""
    existing = kind.model.objects.filter(company=company)
    labels, codes = _natural_keys(kind, existing)
    columns = copyable_columns(kind)
    created, skipped = [], 0
    rows = kind.model.objects.filter(company=source, status="active").order_by("created_at", "pk")
    for row in rows:
        if _clashes(kind, row, labels, codes):
            skipped += 1
            continue
        values = {name: getattr(row, name) for name in columns}
        created.append(kind.model(company=company, created_by=actor, updated_by=actor, **values))
        labels.add(str(getattr(row, kind.label_field)).strip().lower())
        if kind.has_code and row.code:
            codes.add(row.code.strip().upper())
    kind.model.objects.bulk_create(created)
    return {"created": len(created), "skipped": skipped}


def seed_rejection_reasons(company, *, actor=None) -> dict:
    labels = {
        label.lower()
        for label in RejectionReason.objects.filter(company=company).values_list("label", flat=True)
    }
    fresh = [r for r in STANDARD_REJECTION_REASONS if r.lower() not in labels]
    RejectionReason.objects.bulk_create(
        [
            RejectionReason(company=company, label=label, created_by=actor, updated_by=actor)
            for label in fresh
        ]
    )
    return {"created": len(fresh), "skipped": len(STANDARD_REJECTION_REASONS) - len(fresh)}


def seed_standard(kind: Kind, company, *, actor=None) -> dict:
    if kind.slug == "employment-types":
        made = seed_employment_types(company)
        return {"created": made, "skipped": len(DEFAULT_EMPLOYMENT_TYPES) - made}
    return seed_rejection_reasons(company, actor=actor)


def initialise(company, *, options: dict, ctx, request=None) -> dict:
    choices = clean_choices(options)
    summary: dict[str, dict] = {}
    for slug, kind in KINDS.items():
        choice = choices.get(slug) or {"mode": DEFAULT_MODES.get(slug, "empty")}
        mode = choice["mode"]
        entry: dict = {"mode": mode}
        if mode == "copy":
            source = source_company(ctx, choice, f"masters.{choice['index']}")
            entry["source"] = source.slug
            entry.update(copy_kind(kind, source, company, actor=ctx.actor))
        elif mode == "standard":
            entry.update(seed_standard(kind, company, actor=ctx.actor))
        summary[slug] = entry
    record_event(
        event_type="companies.init.masters",
        actor=ctx.actor,
        company=company,
        subject=company,
        request=request,
        source=ctx.source if request is None else None,
        payload={"kinds": summary},
    )
    return summary
