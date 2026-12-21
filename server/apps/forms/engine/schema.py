"""validate_schema: is this form schema acceptable? Returns [] or a list of {path, code, message}.

Order of work: (1) header and structure; if anything is malformed only those errors are returned,
(2) the semantic rules. The TypeScript twin is `client/src/form-engine/engine/validateSchema.ts`.
"""

from __future__ import annotations

import re
from typing import Any

from .constants import (
    CHECKLIST_TYPES,
    CHOICE_TYPES,
    CONDITION_OPS,
    DEFAULT_BLOCK,
    DEFAULT_SECTION_ID,
    FILE_KINDS,
    FILE_MAX_FILES_LIMIT,
    FILE_MAX_MB_LIMIT,
    FORMATS,
    LAYOUTS,
    MAX_CONDITIONS,
    MAX_DEGREE_SUGGESTIONS,
    MAX_HELP,
    MAX_IN_VALUES,
    MAX_LABEL,
    MAX_OPTION_SOURCE_NAME,
    MAX_OPTIONS,
    MAX_QUESTIONS,
    MAX_SECTIONS,
    NO_KNOCKOUT_TYPES,
    OPTION_SOURCE_TYPES,
    PII_CLASSES,
    QUESTION_TYPES,
    SYSTEM_FIELDS,
    TEXT_HARD_MAX,
)
from .messages import SCHEMA_MESSAGES
from .pattern import pattern_problem
from .values import is_int, is_iso_date, is_number, strip_text, text_len

_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_OPTION_SOURCE_KEYS = frozenset({"type", "id", "name"})


def _good_id(value: Any, prefix: str) -> bool:
    return (
        isinstance(value, str)
        and 6 <= len(value) <= 24
        and value[0] == prefix
        and all(c in _ID_CHARS for c in value[1:])
    )


def _blank(value: Any) -> bool:
    return not isinstance(value, str) or strip_text(value) == ""


class _Errors:
    def __init__(self) -> None:
        self.items: list[dict[str, str]] = []

    def add(self, path: str, code: str) -> None:
        self.items.append({"path": path, "code": code, "message": SCHEMA_MESSAGES[code]})


# ---- step 1: structure -------------------------------------------------------------------------


def _structure_conditions(value: Any, path: str, errs: _Errors) -> None:
    if value is None:
        return
    if not isinstance(value, dict) or not isinstance(value.get("all"), list):
        errs.add(path, "structure")
        return
    for i, c in enumerate(value["all"]):
        if (
            not isinstance(c, dict)
            or not isinstance(c.get("questionId"), str)
            or not isinstance(c.get("op"), str)
        ):
            errs.add(f"{path}.all[{i}]", "structure")


def _structure_lists(q: dict, path: str, errs: _Errors) -> None:
    """``optionSource`` (a choice question filled from a master list) and ``degreeSuggestions``
    (an education question's suggested degrees): strict shape, unknown keys refused (U55)."""
    source = q.get("optionSource")
    if source is not None:
        if (
            not isinstance(source, dict)
            or set(source) != _OPTION_SOURCE_KEYS
            or source.get("type") not in OPTION_SOURCE_TYPES
            or not isinstance(source.get("id"), str)
            or not _UUID.fullmatch(source["id"])
            or _blank(source.get("name"))
            or text_len(source["name"]) > MAX_OPTION_SOURCE_NAME
            or q.get("type") not in CHOICE_TYPES
        ):
            errs.add(f"{path}.optionSource", "option_source")
    suggestions = q.get("degreeSuggestions")
    if suggestions is not None and (
        q.get("type") != "education"
        or not isinstance(suggestions, list)
        or any(_blank(s) for s in suggestions)
    ):
        errs.add(f"{path}.degreeSuggestions", "structure")


def _structure_question(q: Any, path: str, errs: _Errors) -> None:
    if not isinstance(q, dict):
        errs.add(path, "structure")
        return
    if not isinstance(q.get("id"), str):
        errs.add(f"{path}.id", "structure")
    if q.get("type") not in QUESTION_TYPES:
        errs.add(f"{path}.type", "structure")
    if _blank(q.get("label")):
        errs.add(f"{path}.label", "structure")
    if not isinstance(q.get("required"), bool):
        errs.add(f"{path}.required", "structure")
    if q.get("pii") not in PII_CLASSES:
        errs.add(f"{path}.pii", "structure")
    for key in ("help",):
        if q.get(key) is not None and not isinstance(q[key], str):
            errs.add(f"{path}.{key}", "structure")
    if q.get("system") is not None and q["system"] not in SYSTEM_FIELDS:
        errs.add(f"{path}.system", "structure")
    if q.get("locked") is not None and not isinstance(q["locked"], bool):
        errs.add(f"{path}.locked", "structure")
    if q.get("allowOther") is not None and not isinstance(q["allowOther"], bool):
        errs.add(f"{path}.allowOther", "structure")
    options = q.get("options")
    if options is not None:
        if not isinstance(options, list):
            errs.add(f"{path}.options", "structure")
        else:
            for i, o in enumerate(options):
                if (
                    not isinstance(o, dict)
                    or not isinstance(o.get("id"), str)
                    or _blank(o.get("label"))
                ):
                    errs.add(f"{path}.options[{i}]", "structure")
    _structure_lists(q, path, errs)
    if q.get("validation") is not None and not isinstance(q["validation"], dict):
        errs.add(f"{path}.validation", "structure")
    _structure_conditions(q.get("conditions"), f"{path}.conditions", errs)
    ko = q.get("knockout")
    if ko is not None and (
        not isinstance(ko, dict)
        or not isinstance(ko.get("op"), str)
        or not isinstance(ko.get("label"), str)
    ):
        errs.add(f"{path}.knockout", "structure")


def _structure(schema: Any, kind: str, errs: _Errors) -> None:
    if not isinstance(schema, dict):
        errs.add("", "structure")
        return
    if not is_int(schema.get("schemaVersion")) or schema.get("schemaVersion") != 1:
        errs.add("schemaVersion", "schema_version")
    if schema.get("kind") not in ("application", "checklist"):
        errs.add("kind", "structure")
    elif schema["kind"] != kind:
        errs.add("kind", "kind_mismatch")
    settings = schema.get("settings")
    if not isinstance(settings, dict) or settings.get("layout") not in LAYOUTS:
        errs.add("settings.layout", "structure")
    sections = schema.get("sections")
    if not isinstance(sections, list):
        errs.add("sections", "structure")
        return
    for si, s in enumerate(sections):
        sp = f"sections[{si}]"
        if not isinstance(s, dict):
            errs.add(sp, "structure")
            continue
        if not isinstance(s.get("id"), str):
            errs.add(f"{sp}.id", "structure")
        if _blank(s.get("title")):
            errs.add(f"{sp}.title", "structure")
        if s.get("description") is not None and not isinstance(s["description"], str):
            errs.add(f"{sp}.description", "structure")
        _structure_conditions(s.get("conditions"), f"{sp}.conditions", errs)
        if not isinstance(s.get("items"), list):
            errs.add(f"{sp}.items", "structure")
            continue
        for qi, q in enumerate(s["items"]):
            _structure_question(q, f"{sp}.items[{qi}]", errs)


# ---- step 2: rules -----------------------------------------------------------------------------


def _value_ok(op: str, value: Any) -> bool:
    """Does `value` fit the operator? (Shared by conditions and knockout rules.)"""
    if op not in CONDITION_OPS:
        return False
    if op in ("is_answered", "is_empty"):
        return True
    if op in ("in", "not_in"):
        return isinstance(value, list) and all(
            isinstance(v, str | bool) or is_number(v) for v in value
        )
    if op in ("equals", "not_equals"):
        return isinstance(value, str | bool) or is_number(value)
    if op == "contains":
        return isinstance(value, str)
    return is_number(value) or is_iso_date(value)  # gt, gte, lt, lte


def _too_many_values(op: str, value: Any) -> bool:
    return op in ("in", "not_in") and isinstance(value, list) and len(value) > MAX_IN_VALUES


def _check_condition_group(group: Any, seen: set[str], path: str, errs: _Errors) -> None:
    if not group:
        return
    if len(group["all"]) > MAX_CONDITIONS:
        errs.add(path, "schema_too_large")
        return
    for i, c in enumerate(group["all"]):
        cp = f"{path}.all[{i}]"
        if c["questionId"] not in seen:
            errs.add(cp, "condition_ref")
        if _too_many_values(c["op"], c.get("value")):
            errs.add(cp, "schema_too_large")
        elif not _value_ok(c["op"], c.get("value")):
            errs.add(cp, "condition_value")


def _int_ge0(v: Any) -> bool:
    return is_int(v) and v >= 0


def _check_validation(q: dict[str, Any], path: str, errs: _Errors) -> None:
    v = q.get("validation") or {}
    vp = f"{path}.validation"
    for key in ("minLength", "maxLength", "minSelected", "maxSelected", "minRows", "decimals"):
        if key in v and not _int_ge0(v[key]):
            errs.add(f"{vp}.{key}", "validation_invalid")
    for key in ("minLength", "maxLength"):
        if key in v and _int_ge0(v[key]) and v[key] > TEXT_HARD_MAX:
            errs.add(f"{vp}.{key}", "validation_invalid")
    for lo, hi in (("minLength", "maxLength"), ("minSelected", "maxSelected"), ("min", "max")):
        if lo in v and hi in v and is_number(v[lo]) and is_number(v[hi]) and v[lo] > v[hi]:
            errs.add(vp, "validation_invalid")
    for key in ("min", "max"):
        if key in v and not is_number(v[key]):
            errs.add(f"{vp}.{key}", "validation_invalid")
    for key in ("minDate", "maxDate"):
        if key in v and not is_iso_date(v[key]):
            errs.add(f"{vp}.{key}", "validation_invalid")
    if (
        "minDate" in v
        and "maxDate" in v
        and is_iso_date(v["minDate"])
        and is_iso_date(v["maxDate"])
        and v["minDate"] > v["maxDate"]
    ):
        errs.add(vp, "validation_invalid")
    if "scaleMax" in v and not (is_int(v["scaleMax"]) and v["scaleMax"] in (5, 10)):
        errs.add(f"{vp}.scaleMax", "validation_invalid")
    if "format" in v and v["format"] not in FORMATS:
        errs.add(f"{vp}.format", "validation_invalid")
    if "accept" in v and not (
        isinstance(v["accept"], list)
        and len(v["accept"]) > 0
        and all(a in FILE_KINDS for a in v["accept"])
    ):
        errs.add(f"{vp}.accept", "validation_invalid")
    if "maxSizeMb" in v and not (
        is_number(v["maxSizeMb"]) and 0 < v["maxSizeMb"] <= FILE_MAX_MB_LIMIT
    ):
        errs.add(f"{vp}.maxSizeMb", "file_limit")
    if "maxFiles" in v and not (
        is_int(v["maxFiles"]) and 1 <= v["maxFiles"] <= FILE_MAX_FILES_LIMIT
    ):
        errs.add(f"{vp}.maxFiles", "file_limit")
    for key in ("patternMessage", "domainHint", "minLabel", "maxLabel"):
        if key in v and not isinstance(v[key], str):
            errs.add(f"{vp}.{key}", "validation_invalid")
    if "mustBeTrue" in v and not isinstance(v["mustBeTrue"], bool):
        errs.add(f"{vp}.mustBeTrue", "validation_invalid")
    if "pattern" in v:
        if not isinstance(v["pattern"], str):
            errs.add(f"{vp}.pattern", "validation_invalid")
        elif pattern_problem(v["pattern"]):
            errs.add(f"{vp}.pattern", "invalid_pattern")


def _has_conditions(group: Any) -> bool:
    return bool(group) and len(group.get("all", [])) > 0


def _check_default_item(q: dict[str, Any], index: int, path: str, errs: _Errors) -> None:
    qid, system, qtype = DEFAULT_BLOCK[index]
    v = q.get("validation") or {}
    bad = (
        q.get("system") != system
        or q.get("type") != qtype
        or q.get("locked") is not True
        or q.get("required") is not True
        or _has_conditions(q.get("conditions"))
    )
    if system == "email" and v.get("format") != "email":
        bad = True
    if system == "resume" and not (
        v.get("accept") == ["pdf"]
        and is_number(v.get("maxSizeMb"))
        and v["maxSizeMb"] <= 5
        and v.get("maxFiles") == 1
    ):
        bad = True
    if system == "declaration" and v.get("mustBeTrue") is not True:
        bad = True
    if bad:
        errs.add(path, "default_block_invalid")


def _check_rules(schema: dict[str, Any], errs: _Errors) -> None:
    is_app = schema["kind"] == "application"
    sections = schema["sections"]
    seen_ids: set[str] = set()
    seen_questions: set[str] = set()

    if is_app:
        first = sections[0] if sections else None
        ids = [q.get("id") for q in first["items"][:5]] if first else []
        if not first or first["id"] != DEFAULT_SECTION_ID or ids != [d[0] for d in DEFAULT_BLOCK]:
            errs.add("sections[0]", "default_block_missing")
        elif _has_conditions(first.get("conditions")):
            errs.add("sections[0].conditions", "default_block_invalid")

    for si, s in enumerate(sections):
        sp = f"sections[{si}]"
        if not _good_id(s["id"], "s"):
            errs.add(f"{sp}.id", "bad_id")
        if s["id"] in seen_ids:
            errs.add(f"{sp}.id", "duplicate_id")
        seen_ids.add(s["id"])
        _check_condition_group(s.get("conditions"), seen_questions, f"{sp}.conditions", errs)
        if text_len(s["title"]) > MAX_LABEL or text_len(s.get("description") or "") > MAX_HELP:
            errs.add(sp, "text_too_long")
        in_default = is_app and s["id"] == DEFAULT_SECTION_ID
        for qi, q in enumerate(s["items"]):
            qp = f"{sp}.items[{qi}]"
            if not _good_id(q["id"], "q"):
                errs.add(f"{qp}.id", "bad_id")
            if q["id"] in seen_ids:
                errs.add(f"{qp}.id", "duplicate_id")
            seen_ids.add(q["id"])
            qtype = q["type"]
            if text_len(q["label"]) > MAX_LABEL or text_len(q.get("help") or "") > MAX_HELP:
                errs.add(qp, "text_too_long")
            # system questions
            if q.get("system") is not None:
                allowed = in_default and qi < 5 and q["id"] == DEFAULT_BLOCK[qi][0]
                if not allowed:
                    errs.add(f"{qp}.system", "system_misplaced")
            if in_default and qi < 5 and q["id"] == DEFAULT_BLOCK[qi][0]:
                _check_default_item(q, qi, qp, errs)
            if not is_app and qtype not in CHECKLIST_TYPES:
                errs.add(f"{qp}.type", "forbidden_type")
            if qtype == "compensation" and q["pii"] != "sensitive_pii":
                errs.add(f"{qp}.pii", "compensation_pii")
            # options
            options = q.get("options") or []
            if len(options) > MAX_OPTIONS:
                errs.add(f"{qp}.options", "schema_too_large")
                options = options[:MAX_OPTIONS]
            if any(text_len(o["label"]) > MAX_LABEL for o in options):
                errs.add(f"{qp}.options", "text_too_long")
            if qtype in CHOICE_TYPES and len(options) == 0:
                errs.add(f"{qp}.options", "options_required")
            suggestions = q.get("degreeSuggestions") or []
            if len(suggestions) > MAX_DEGREE_SUGGESTIONS:
                errs.add(f"{qp}.degreeSuggestions", "schema_too_large")
            elif any(text_len(s) > MAX_LABEL for s in suggestions):
                errs.add(f"{qp}.degreeSuggestions", "text_too_long")
            option_ids: set[str] = set()
            for oi, o in enumerate(options):
                if not _good_id(o["id"], "o"):
                    errs.add(f"{qp}.options[{oi}].id", "bad_id")
                if o["id"] in option_ids:
                    errs.add(f"{qp}.options[{oi}].id", "duplicate_id")
                option_ids.add(o["id"])
            # conditions only see earlier questions (the question itself is added afterwards)
            _check_condition_group(q.get("conditions"), seen_questions, f"{qp}.conditions", errs)
            # knockout
            ko = q.get("knockout")
            if ko is not None and _too_many_values(ko["op"], ko.get("value")):
                errs.add(f"{qp}.knockout", "schema_too_large")
            elif ko is not None and (
                not is_app
                or qtype in NO_KNOCKOUT_TYPES
                or _blank(ko.get("label"))
                or not _value_ok(ko["op"], ko.get("value"))
            ):
                errs.add(f"{qp}.knockout", "knockout_invalid")
            _check_validation(q, qp, errs)
            seen_questions.add(q["id"])


def _too_large(schema: Any, errs: _Errors) -> bool:
    """Cheap size caps on the outline, before anything is walked in depth."""
    if not isinstance(schema, dict) or not isinstance(schema.get("sections"), list):
        return False
    sections = schema["sections"]
    if len(sections) > MAX_SECTIONS:
        errs.add("sections", "schema_too_large")
        return True
    total = sum(
        len(s["items"])
        for s in sections
        if isinstance(s, dict) and isinstance(s.get("items"), list)
    )
    if total > MAX_QUESTIONS:
        errs.add("sections", "schema_too_large")
        return True
    return False


def validate_schema(schema: Any, *, kind: str) -> list[dict[str, str]]:
    errs = _Errors()
    if _too_large(schema, errs):
        return errs.items
    _structure(schema, kind, errs)
    if errs.items:
        return errs.items
    _check_rules(schema, errs)
    return errs.items
