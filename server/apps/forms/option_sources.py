"""Option sources (U55): a choice question filled from a master list keeps ``optionSource``.

The options themselves are copied into the schema when the person picks the list, so the public
apply flow never reads masters. ``optionSource`` is only a bookmark for the builder ("From list:
<name> - Refresh - Unlink"); it carries ids of the company's own rows, so:

* a draft, template or version may only name lists of its own company (``check_company_sources``);
* the public form payload leaves it out (``public_schema``): visitors get the copied options and
  no ``optionSource`` and so no master row id (SEC-V16-04). Each copied option id is the last 12 hex
  digits of its row's UUID (``option_id_for``): 48 random bits of it, not the whole id, so it cannot
  be used to read the row, and the list endpoints are authenticated and company scoped (AS-279).
"""

from __future__ import annotations

import copy
import uuid
from typing import Any

from apps.masters.models import AnswerList
from core.errors import ValidationFailed

QUALIFICATIONS = "qualifications"
ANSWER_LIST = "answerList"
# The Qualifications master is one list per company, so there is no row to name: its source id
# is the nil UUID (the client sends the same constant). Any other id, a company's included, is
# refused.
QUALIFICATIONS_SOURCE_ID = uuid.UUID(int=0)


def option_id_for(row_id) -> str:
    """Option id of a master row: ``"o"`` + the last 12 hex digits of its id.

    Twin of ``listOptionId`` in ``client/src/form-engine/builder/optionSource.ts``: the same row
    always gives the same option id, so a refresh keeps the ids of unchanged items. (The first
    digits of a UUIDv7 are a timestamp, so the random tail is used. Two rows of one list can in
    theory share the tail, 2^-48 per pair; the client then gives the later option a fresh id.)
    """
    return "o" + uuid.UUID(str(row_id)).hex[-12:]


def _sources(schema: dict) -> list[tuple[str, dict]]:
    """``(path, optionSource)`` of every question that has one (shape already checked)."""
    found: list[tuple[str, dict]] = []
    for si, section in enumerate(schema.get("sections") or []):
        if not isinstance(section, dict):
            continue
        for qi, q in enumerate(section.get("items") or []):
            source = q.get("optionSource") if isinstance(q, dict) else None
            if isinstance(source, dict):
                found.append((f"sections[{si}].items[{qi}].optionSource", source))
    return found


def check_company_sources(schema: dict, company) -> None:
    """Refuse (400, ``fieldErrors`` keyed by path) an ``optionSource`` of another company.

    For ``qualifications`` the id must be ``QUALIFICATIONS_SOURCE_ID`` (the list is always the
    company's own, read by the builder through company-scoped endpoints); for ``answerList`` it is
    the id of an answer list that must belong to ``company`` (active or not: a list switched off
    later must not break saving an old draft).
    """
    found = _sources(schema)
    if not found:
        return
    wanted: set[uuid.UUID] = set()
    for _, source in found:
        if source.get("type") == ANSWER_LIST:
            try:
                wanted.add(uuid.UUID(str(source.get("id"))))
            except ValueError:
                pass
    own = set(
        AnswerList.objects.filter(company=company, pk__in=wanted).values_list("pk", flat=True)
    )
    errors: dict[str, list[str]] = {}
    for path, source in found:
        ok = False
        try:
            ref = uuid.UUID(str(source.get("id")))
        except ValueError:
            ref = None
        if ref is not None:
            if source.get("type") == QUALIFICATIONS:
                ok = ref == QUALIFICATIONS_SOURCE_ID
            elif source.get("type") == ANSWER_LIST:
                ok = ref in own
        if not ok:
            errors[path] = ["That list is not available in this company."]
    if errors:
        raise ValidationFailed(
            "A question uses a list that is not available in this company.", field_errors=errors
        )


def public_schema(schema: Any) -> Any:
    """Copy of a form schema for visitors: no ``optionSource`` (internal ids), all else as is."""
    if not isinstance(schema, dict):
        return schema
    out = copy.deepcopy(schema)
    for section in out.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for q in section.get("items") or []:
            if isinstance(q, dict):
                q.pop("optionSource", None)
    return out
