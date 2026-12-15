"""The master kinds and what is different between them (CONTRACTS 4.18, brief U09, V1.6 U44).

``slug`` is the URL and import entity name; ``entity`` is the singular used in event names
(``masters.department.created``) and in the screen title of exports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.db import models

from apps.masters.models import (
    MAX_SKILL_LEN,
    REASON_CATEGORIES,
    AnswerList,
    AnswerListItem,
    Department,
    EmploymentType,
    Location,
    Qualification,
    ReasonOption,
    RejectionReason,
    Signatory,
    Skill,
)

# Department codes go into application numbers (VDTC-AUD-2026-0042): letters and digits only,
# starting with a letter, so the hyphen-separated number stays easy to read and split (AS-65).
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9]{1,15}$")


@dataclass(frozen=True)
class ExtraField:
    """A field a master kind has besides its label and code (V1.6, U44).

    ``type`` is ``text`` (tidied single line), ``choice`` (one of ``choices``) or ``int``
    (``min_value``..``max_value``). Serializer, service checks, payload, export and import
    columns are all generated from these, so adding a field to a kind is one line here plus the
    model column.
    """

    name: str  # snake_case model field and payload key (single word: it is also an import key)
    title: str  # column header in exports and imports
    type: str = "text"
    max_length: int = 200
    required: bool = False
    choices: tuple[tuple[str, str], ...] = ()  # (value, label)
    min_value: int = 0
    max_value: int = 9999
    help: str = ""
    example: str = ""

    @property
    def choice_values(self) -> tuple[str, ...]:
        return tuple(value for value, _ in self.choices)

    def display(self, value) -> str:
        if self.type == "choice":
            return dict(self.choices).get(value, value or "")
        return "" if value is None else str(value)


@dataclass(frozen=True)
class ChildSpec:
    """Ordered child rows owned by one master row (the items of an answer list)."""

    model: type[models.Model]
    fk: str  # field on the child that points at the master row
    label_max: int = 200
    max_items: int = 100


@dataclass(frozen=True)
class Kind:
    slug: str
    entity: str
    model: type[models.Model]
    label_field: str  # "name" or "label"
    has_code: bool
    code_required: bool
    plural_title: str  # export screen name
    singular_title: str
    label_max: int = 120
    label_title: str = "Name"  # export column header of the label
    import_title: str = "Name"  # import column header of the label
    import_example: str = ""
    extra_fields: tuple[ExtraField, ...] = ()
    # Extra fields that, with the label, make a row unique (reasons: the same label may exist
    # in two categories). The label is compared ignoring case.
    scope_fields: tuple[str, ...] = ()
    children: ChildSpec | None = None
    ordering: tuple[str, ...] = ()  # default list order; empty means the label

    @property
    def search_paths(self) -> list[str]:
        return [self.label_field, "code"] if self.has_code else [self.label_field]

    @property
    def default_ordering(self) -> tuple[str, ...]:
        return self.ordering or (self.label_field,)

    def event(self, verb: str) -> str:
        return f"masters.{self.entity}.{verb}"

    def extra(self, name: str) -> ExtraField:
        return next(f for f in self.extra_fields if f.name == name)


KINDS: dict[str, Kind] = {
    k.slug: k
    for k in (
        Kind(
            "departments", "department", Department, "name", True, True,
            "Departments", "department", import_example="Audit",
        ),
        Kind(
            "locations", "location", Location, "name", True, False, "Locations", "location",
            import_example="New Delhi",
            extra_fields=(
                ExtraField(
                    "address", "Address", max_length=300,
                    help="Optional. Offered as the venue when scheduling interviews.",
                    example="5th Floor, 12 Connaught Place, New Delhi",
                ),
            ),
        ),
        Kind(
            "employment-types", "employment_type", EmploymentType, "name", False, False,
            "Employment types", "employment type", label_max=80, import_example="Full-time",
        ),
        Kind(
            "rejection-reasons", "rejection_reason", RejectionReason, "label", False, False,
            "Rejection reasons", "rejection reason", label_max=200, label_title="Reason",
            import_title="Label", import_example="Skills do not match",
        ),
        # --- V1.6 (U44) ---
        Kind(
            "skills", "skill", Skill, "name", False, False, "Skills", "skill",
            label_max=MAX_SKILL_LEN, import_example="MS Excel",
        ),
        Kind(
            "qualifications", "qualification", Qualification, "name", False, False,
            "Qualifications", "qualification", import_example="Chartered Accountant",
        ),
        Kind(
            "answer-lists", "answer_list", AnswerList, "name", False, False,
            "Answer lists", "answer list", import_example="Notice period",
            extra_fields=(
                ExtraField("description", "Description", max_length=300),
            ),
            children=ChildSpec(AnswerListItem, "answer_list"),
        ),
        Kind(
            "reasons", "reason", ReasonOption, "label", False, False,
            "Reason lists", "reason", label_max=200, label_title="Reason",
            import_title="Label", import_example="Found another job",
            extra_fields=(
                ExtraField(
                    "category", "Category", "choice", required=True, choices=REASON_CATEGORIES,
                    example="Offer declined by candidate",
                ),
                ExtraField(
                    "position", "Position", "int",
                    help="Optional. Lower numbers are listed first.", example="1",
                ),
            ),
            scope_fields=("category",),
            ordering=("category", "position", "label"),
        ),
        Kind(
            "signatories", "signatory", Signatory, "name", False, False,
            "Signatories", "signatory", import_example="Anita Rao",
            extra_fields=(
                ExtraField(
                    "title", "Title", required=True, max_length=120, example="Director, HR",
                ),
            ),
        ),
    )
}  # fmt: skip

DEFAULT_EMPLOYMENT_TYPES = (
    "Full-time",
    "Part-time",
    "Contract",
    "Internship",
    "Articleship",
    "Trainee",
)  # F06


def get_kind(slug: str) -> Kind:
    from core.errors import NotFound

    try:
        return KINDS[slug]
    except KeyError:
        raise NotFound("We could not find that master list.") from None
