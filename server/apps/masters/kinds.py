"""The four master kinds and what is different between them (CONTRACTS section 4.18, brief U09).

``slug`` is the URL and import entity name; ``entity`` is the singular used in event names
(``masters.department.created``) and in the screen title of exports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.db import models

from apps.masters.models import Department, EmploymentType, Location, RejectionReason

# Department codes go into application numbers (VDTC-AUD-2026-0042): letters and digits only,
# starting with a letter, so the hyphen-separated number stays easy to read and split (AS-65).
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9]{1,15}$")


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

    @property
    def search_paths(self) -> list[str]:
        return [self.label_field, "code"] if self.has_code else [self.label_field]

    def event(self, verb: str) -> str:
        return f"masters.{self.entity}.{verb}"


KINDS: dict[str, Kind] = {
    k.slug: k
    for k in (
        Kind(
            "departments", "department", Department, "name", True, True,
            "Departments", "department",
        ),
        Kind("locations", "location", Location, "name", True, False, "Locations", "location"),
        Kind(
            "employment-types", "employment_type", EmploymentType, "name", False, False,
            "Employment types", "employment type",
        ),
        Kind(
            "rejection-reasons", "rejection_reason", RejectionReason, "label", False, False,
            "Rejection reasons", "rejection reason",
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
