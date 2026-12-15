"""Masters for a new company: per master kind, start empty / copy from a company / standard set.

Registered as the ``masters`` company initialiser (``apps/masters/registrations.py``) and run by
``apps.companies.services.initialise.initialise_company``. Options slice::

    {"choices": [{"kind": "departments", "mode": "copy", "source": "vdtc"},
                 {"kind": "employment-types", "mode": "standard"}, ...]}

A kind that is not mentioned gets its default (``DEFAULT_MODES``): standard set for employment
types and rejection reasons, empty for everything else. Standard sets exist for employment types,
rejection reasons, qualifications and the reason lists (``standard_kinds``); skills, answer lists,
signatories, departments and locations are company specific, so they have none. Modes:

``empty``     nothing is created (the Excel import on the Masters screen stays available);
``copy``      the *active* rows of ``source`` become new rows owned by the new company: every plain
              column of the model is copied (so extra fields of a kind come along without a change
              here), the ordered child rows of a kind (the items of an answer list) are copied with
              their parent, a row that would clash with an existing one (same name, or same name
              and scope such as a reason's category; or same code, ignoring case) is skipped and
              its children are left alone, nothing is ever overwritten;
``standard``  the app's built-in list (``STANDARD_SETS``), existing names left alone.

Both modes are idempotent: a second run finds everything already there and creates nothing.
The generic copy works from the ``KINDS`` registry only, so a kind added there is copied too.
"""

from __future__ import annotations

from apps.companies.services.initialise import clean_mode, source_company
from apps.masters.kinds import DEFAULT_EMPLOYMENT_TYPES, KINDS, Kind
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
STANDARD_QUALIFICATIONS = (
    "Chartered Accountant",
    "CA Intermediate",
    "B.Com",
    "M.Com",
    "MBA",
    "Other",
)
STANDARD_REASONS = {
    "offer_decline": (
        "Accepted another offer",
        "Salary is lower than expected",
        "Location or relocation",
        "Personal reasons",
    ),
    "offer_withdraw": (
        "Candidate is no longer suitable",
        "Position has been cancelled",
        "Documents could not be verified",
    ),
    "offer_revise": ("Salary or terms changed", "Joining date changed", "Designation changed"),
    "candidate_withdraw": ("Found another job", "Not interested any more", "Personal reasons"),
    "document_reupload": ("File is unclear", "Wrong document uploaded", "Document has expired"),
    "interview_cancel": ("Panel member unavailable", "Position on hold", "Candidate request"),
    "interview_postpone": ("Panel member unavailable", "Candidate request", "Venue not available"),
    "interview_cant_attend": (
        "Clash with another commitment",
        "Not well",
        "Travel problem",
    ),
}


def _standard_rows(slug: str) -> list[dict]:
    """The built-in rows of a kind as create values (label, plus its extra fields)."""
    if slug == "rejection-reasons":
        return [{"label": label} for label in STANDARD_REJECTION_REASONS]
    if slug == "qualifications":
        return [{"name": name} for name in STANDARD_QUALIFICATIONS]
    if slug == "reasons":
        return [
            {"category": category, "label": label, "position": position}
            for category, labels in STANDARD_REASONS.items()
            for position, label in enumerate(labels, start=1)
        ]
    return []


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
    return ("employment-types", "rejection-reasons", "qualifications", "reasons")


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


class _Taken:
    """What a new row of one kind must not repeat in the target company."""

    def __init__(self, kind: Kind, rows) -> None:
        self.kind = kind
        self.keys: set[tuple] = set()
        self.codes: set[str] = set()
        for row in rows:
            self.add(row)

    def _key(self, row) -> tuple:
        label = str(getattr(row, self.kind.label_field)).strip().lower()
        return (label, *(str(getattr(row, f)) for f in self.kind.scope_fields))

    def _code(self, row) -> str:
        return (getattr(row, "code", "") or "").strip().upper() if self.kind.has_code else ""

    def clashes(self, row) -> bool:
        code = self._code(row)
        if self.kind.slug == "departments":  # unique by code only (names may repeat)
            return code in self.codes
        return self._key(row) in self.keys or (bool(code) and code in self.codes)

    def add(self, row) -> None:
        self.keys.add(self._key(row))
        if self._code(row):
            self.codes.add(self._code(row))


def copyable_columns(model) -> list[str]:
    """The plain columns of a model that make up a row's content (extra fields included)."""
    return [
        f.name
        for f in model._meta.concrete_fields
        if f.name not in _NOT_COPIED and not f.is_relation
    ]


def _insert(kind: Kind, company, candidates: list, source_of: dict, actor) -> dict:
    """Create the non-clashing ``candidates`` (unsaved rows) and their children; the counts."""
    taken = _Taken(kind, kind.model.objects.filter(company=company))
    fresh, skipped = [], 0
    for row in candidates:
        if taken.clashes(row):
            skipped += 1
            continue
        taken.add(row)
        fresh.append(row)
    kind.model.objects.bulk_create(fresh)
    counts = {"created": len(fresh), "skipped": skipped}
    if kind.children is not None:
        child = kind.children
        columns = copyable_columns(child.model)
        items = []
        for row in fresh:
            source = source_of.get(row.pk)
            if source is None:
                continue
            for item in child.model.objects.filter(**{child.fk: source}).order_by(
                "position", "created_at"
            ):
                items.append(
                    child.model(
                        company=company,
                        created_by=actor,
                        updated_by=actor,
                        **{child.fk: row},
                        **{name: getattr(item, name) for name in columns},
                    )
                )
        child.model.objects.bulk_create(items)
        counts["items_created"] = len(items)
    return counts


def copy_kind(kind: Kind, source, company, *, actor=None) -> dict:
    """Copy the active rows of ``source`` for one kind (and their children) into ``company``."""
    columns = copyable_columns(kind.model)
    candidates, source_of = [], {}
    rows = kind.model.objects.filter(company=source, status="active").order_by("created_at", "pk")
    for row in rows:
        copy = kind.model(
            company=company,
            created_by=actor,
            updated_by=actor,
            **{name: getattr(row, name) for name in columns},
        )
        candidates.append(copy)
        source_of[copy.pk] = row
    return _insert(kind, company, candidates, source_of, actor)


def seed_standard(kind: Kind, company, *, actor=None) -> dict:
    if kind.slug == "employment-types":
        made = seed_employment_types(company)
        return {"created": made, "skipped": len(DEFAULT_EMPLOYMENT_TYPES) - made}
    candidates = [
        kind.model(company=company, created_by=actor, updated_by=actor, **values)
        for values in _standard_rows(kind.slug)
    ]
    return _insert(kind, company, candidates, {}, actor)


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
