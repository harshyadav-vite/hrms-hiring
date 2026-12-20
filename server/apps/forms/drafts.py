"""Draft rules shared by application forms, form templates and document checklists (U13).

A draft is saved while somebody is still typing, so a blank label or an unfinished option list must
not stop an autosave. Publishing is strict (``validate_schema`` must return nothing). The split:

* ``HARD_CODES``: problems that mean the document is broken or unsafe (bad id, wrong type for the
  kind, locked block edited, size caps). These refuse the save with ``fieldErrors`` keyed by schema
  path.
* everything else (blank text, no options yet, a half-written condition or pattern) is stored and
  reported back as ``problems`` so the builder can show them; publish refuses until they are gone.

Blank texts are filled in on a *copy* before the engine runs, because the engine returns only
structure errors while any text is blank and would hide the real problems (same trick as the
builder, AS-126).
"""

from __future__ import annotations

import copy
import json
from typing import Any

from apps.forms.engine import default_application_schema, validate_schema
from apps.forms.engine.constants import DEFAULT_BLOCK, DEFAULT_SECTION_ID
from apps.forms.option_sources import check_company_sources
from core.errors import ValidationFailed

# Refused on save. Anything else the engine reports is a draft-time problem, not a refusal.
HARD_CODES = frozenset(
    {
        "structure",
        "schema_version",
        "kind_mismatch",
        "bad_id",
        "duplicate_id",
        "default_block_missing",
        "default_block_invalid",
        "system_misplaced",
        "forbidden_type",
        "file_limit",
        "compensation_pii",
        "option_source",
        "schema_too_large",
        "text_too_long",
    }
)

MAX_SCHEMA_BYTES = 1_000_000  # the engine caps counts; this caps bytes (strings, nesting)
LOCKED_PATH = "sections[0]"
DECLARATION_NOTICE = (
    "The declaration wording comes from Company settings, so it was put back to the company text."
)


def json_size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _fill_blanks(schema: Any) -> Any:
    """Copy of ``schema`` with blank titles and labels filled so the engine reaches its rules."""
    out = copy.deepcopy(schema)
    if not isinstance(out, dict) or not isinstance(out.get("sections"), list):
        return out

    def blank(value: Any) -> bool:
        return not isinstance(value, str) or value.strip() == ""

    for s in out["sections"]:
        if not isinstance(s, dict):
            continue
        if blank(s.get("title")):
            s["title"] = "Untitled"
        for q in s.get("items") if isinstance(s.get("items"), list) else []:
            if not isinstance(q, dict):
                continue
            if blank(q.get("label")):
                q["label"] = "Untitled"
            if isinstance(q.get("options"), list):
                for o in q["options"]:
                    if isinstance(o, dict) and blank(o.get("label")):
                        o["label"] = "Untitled"
            ko = q.get("knockout")
            if isinstance(ko, dict) and blank(ko.get("label")):
                ko["label"] = "Untitled"
    return out


def _errors_by_path(problems: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for p in problems:
        out.setdefault(p["path"] or "schema", []).append(p["message"])
    return out


def _clean_none(value: Any) -> Any:
    """Drop ``None`` values so ``{"help": None}`` and a missing ``help`` compare equal."""
    if isinstance(value, dict):
        return {k: _clean_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_clean_none(v) for v in value]
    return value


def canonical_default_section(declaration_text: str) -> dict:
    return copy.deepcopy(default_application_schema(declaration_text)["sections"][0])


def apply_default_block(schema: dict, declaration_text: str) -> dict:
    """Return ``schema`` with the locked default block in place and set to the company text.

    The five system questions are replaced by the canonical ones; any extra questions after them in
    ``sdefault`` and every other section stay. Used when a template is loaded (F13) and on
    every save.
    """
    out = copy.deepcopy(schema)
    canon = canonical_default_section(declaration_text)
    sections = out.get("sections") if isinstance(out.get("sections"), list) else []
    first = sections[0] if sections and isinstance(sections[0], dict) else None
    if first is not None and first.get("id") == DEFAULT_SECTION_ID:
        items = first.get("items") if isinstance(first.get("items"), list) else []
        extras = [q for q in items if not _is_system_question(q)]
        canon["items"] = canon["items"] + extras
        rest = sections[1:]
    else:
        rest = [
            s for s in sections if not (isinstance(s, dict) and s.get("id") == DEFAULT_SECTION_ID)
        ]
    out["sections"] = [canon, *rest]
    return out


def _is_system_question(q: Any) -> bool:
    return isinstance(q, dict) and q.get("id") in {d[0] for d in DEFAULT_BLOCK}


def check_locked_block(schema: dict, declaration_text: str) -> dict[str, list[str]]:
    """Field errors when the locked block was removed or edited (F13). The declaration's *wording*
    is not an error: ``prepare_application`` puts the company text back."""
    canon = canonical_default_section(declaration_text)
    sections = schema.get("sections") if isinstance(schema.get("sections"), list) else []
    first = sections[0] if sections and isinstance(sections[0], dict) else None
    if first is None or first.get("id") != DEFAULT_SECTION_ID:
        return {
            LOCKED_PATH: [
                "The details block (name, email, phone, resume, declaration) is required."
            ]
        }
    errors: dict[str, list[str]] = {}
    for key in ("title", "description", "conditions"):
        if _clean_none(first.get(key)) != _clean_none(canon.get(key)):
            errors[f"{LOCKED_PATH}.{key}"] = ["The details block cannot be changed."]
    items = first.get("items") if isinstance(first.get("items"), list) else []
    for i, want in enumerate(canon["items"]):
        got = items[i] if i < len(items) else None
        path = f"{LOCKED_PATH}.items[{i}]"
        if not isinstance(got, dict):
            errors[path] = ["This question belongs to the details block and cannot be removed."]
            continue
        want_c, got_c = _clean_none(want), _clean_none(got)
        if want.get("system") == "declaration":
            want_c.pop("label", None)
            got_c.pop("label", None)
        if got_c != want_c:
            errors[path] = ["This question belongs to the details block and cannot be changed."]
    return errors


def _checklist_logic(schema: dict) -> dict[str, list[str]]:
    """A checklist has no logic: no section or item conditions and no knockout (CONTRACTS 7)."""
    errors: dict[str, list[str]] = {}
    sections = schema.get("sections") if isinstance(schema.get("sections"), list) else []
    for si, s in enumerate(sections):
        if not isinstance(s, dict):
            continue
        if _clean_none(s.get("conditions")):
            errors[f"sections[{si}].conditions"] = ["A document checklist has no conditions."]
        items = s.get("items") if isinstance(s.get("items"), list) else []
        for qi, q in enumerate(items):
            if not isinstance(q, dict):
                continue
            if _clean_none(q.get("conditions")):
                errors[f"sections[{si}].items[{qi}].conditions"] = [
                    "A document checklist has no conditions."
                ]
            if q.get("knockout") is not None:
                errors[f"sections[{si}].items[{qi}].knockout"] = [
                    "A document checklist has no knockout rules."
                ]
    return errors


def prepare(
    schema: Any, *, kind: str, declaration_text: str = "", company: Any = None
) -> tuple[dict, list[str]]:
    """Check a schema a person sent and return ``(schema_to_store, notices)``.

    Raises ``ValidationFailed`` with ``fieldErrors`` keyed by schema path when it is broken or the
    locked block was edited. Blank texts and unfinished rules are allowed (see module docstring).
    With ``company`` given, every ``optionSource`` must name a list of that company (U55).
    """
    if not isinstance(schema, dict):
        raise ValidationFailed(
            "The form is not valid.", field_errors={"schema": ["The form is not valid."]}
        )
    if json_size(schema) > MAX_SCHEMA_BYTES:
        raise ValidationFailed(
            "That form is too large to save.",
            code="PAYLOAD_TOO_LARGE",
            field_errors={"schema": ["The form is too large."]},
        )
    notices: list[str] = []
    stored = schema
    if kind == "application":
        locked_errors = check_locked_block(schema, declaration_text)
        if locked_errors:
            raise ValidationFailed(
                "The details block (name, email, phone, resume, declaration) cannot be changed.",
                field_errors=locked_errors,
            )
        stored = apply_default_block(schema, declaration_text)
        first = schema["sections"][0]["items"]
        if first[4].get("label") != declaration_text:
            notices.append(DECLARATION_NOTICE)
    if kind == "checklist":
        logic_errors = _checklist_logic(schema)
        if logic_errors:
            raise ValidationFailed(
                "A document checklist cannot have conditions or knockout rules.",
                field_errors=logic_errors,
            )
    hard = [p for p in validate_schema(_fill_blanks(stored), kind=kind) if p["code"] in HARD_CODES]
    if hard:
        raise ValidationFailed(
            "The form has problems that must be fixed before it can be saved.",
            field_errors=_errors_by_path(hard),
        )
    if company is not None:
        check_company_sources(stored, company)
    return stored, notices


def problems(schema: dict, *, kind: str) -> list[dict]:
    """Everything ``validate_schema`` reports (what publishing would refuse)."""
    return validate_schema(schema, kind=kind)


def require_publishable(schema: dict, *, kind: str) -> None:
    found = problems(schema, kind=kind)
    if found:
        raise ValidationFailed(
            "Fix the problems in the form before publishing it.",
            field_errors=_errors_by_path(found),
        )


def question_count(schema: dict) -> int:
    return sum(len(s.get("items", [])) for s in schema.get("sections", []))
