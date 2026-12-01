"""Conditions (AND groups, AS-12), visibility and knockout evaluation.

Semantics (identical in `client/src/form-engine/engine/logic.ts`):
- Questions are walked in document order. A question is visible when its section's group and its own
  group hold. The answer of a hidden question counts as unanswered for later conditions.
- An unanswered question makes only `is_empty`, `not_equals` and `not_in` true.
- Comparisons are strict about types: numbers with numbers, text with text, booleans with booleans.
  `gt/gte/lt/lte` compare numbers, or two ISO dates as text; anything else is false.
- `contains` is a case-sensitive substring on text and membership on a list.
"""

from __future__ import annotations

from typing import Any

from .rules import is_empty
from .values import coerce_number, is_iso_date, is_number, norm_text, strip_text


def _scalar_eq(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if is_number(a) and is_number(b):
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return False


def comparable(q: dict[str, Any], raw: Any) -> Any:
    """The answer reduced to what operators compare; None when unanswered."""
    qtype = q["type"]
    if is_empty(qtype, raw):
        return None
    if qtype == "multiple_choice":
        return (
            strip_text(raw["optionId"])
            if isinstance(raw, dict) and isinstance(raw.get("optionId"), str)
            else None
        )
    if qtype == "compensation":
        return coerce_number(raw.get("amount")) if isinstance(raw, dict) else None
    if qtype in ("number", "linear_scale"):
        n = coerce_number(raw)
        return n if n is not None else raw
    if isinstance(raw, str):
        return norm_text(raw)
    return raw


def _in(a: Any, values: Any) -> bool:
    if a is None or not isinstance(values, list):
        return False
    items = a if isinstance(a, list) else [a]
    return any(_scalar_eq(x, y) for x in items for y in values)


def _equals(a: Any, v: Any) -> bool:
    if a is None:
        return False
    if isinstance(a, list):
        want = v if isinstance(v, list) else [v]
        return sorted(set(map(str, a))) == sorted(set(map(str, want))) and all(
            isinstance(x, str) for x in a
        )
    return _scalar_eq(a, v)


def _order(a: Any, v: Any, op: str) -> bool:
    if is_number(a) and is_number(v):
        x, y = a, v
    elif isinstance(a, str) and isinstance(v, str) and is_iso_date(a) and is_iso_date(v):
        x, y = a, v
    else:
        return False
    return {"gt": x > y, "gte": x >= y, "lt": x < y, "lte": x <= y}[op]


def evaluate(op: str, value: Any, a: Any) -> bool:
    if op == "is_answered":
        return a is not None
    if op == "is_empty":
        return a is None
    if op == "equals":
        return _equals(a, value)
    if op == "not_equals":
        return not _equals(a, value)
    if op == "in":
        return _in(a, value)
    if op == "not_in":
        return not _in(a, value)
    if op == "contains":
        if a is None:
            return False
        if isinstance(a, list):
            return any(_scalar_eq(x, value) for x in a)
        return isinstance(a, str) and isinstance(value, str) and value in a
    if op in ("gt", "gte", "lt", "lte"):
        return _order(a, value, op)
    return False


def _group_holds(group: Any, effective: dict[str, Any], types: dict[str, dict[str, Any]]) -> bool:
    if not isinstance(group, dict) or not isinstance(group.get("all"), list):
        return True
    for c in group["all"]:
        q = types.get(c.get("questionId"))
        a = comparable(q, effective.get(c["questionId"])) if q is not None else None
        if not evaluate(c.get("op"), c.get("value"), a):
            return False
    return True


def visibility(
    schema: dict[str, Any], answers: dict[str, Any]
) -> tuple[set[str], set[str], dict[str, Any]]:
    """(visible question ids, visible section ids, answers of visible questions)."""
    if not isinstance(answers, dict):
        answers = {}
    questions: dict[str, dict[str, Any]] = {}
    for s in schema["sections"]:
        for q in s["items"]:
            questions[q["id"]] = q
    visible_q: set[str] = set()
    visible_s: set[str] = set()
    effective: dict[str, Any] = {}
    for s in schema["sections"]:
        section_on = _group_holds(s.get("conditions"), effective, questions)
        if section_on:
            visible_s.add(s["id"])
        for q in s["items"]:
            if section_on and _group_holds(q.get("conditions"), effective, questions):
                visible_q.add(q["id"])
                if q["id"] in answers:
                    effective[q["id"]] = answers[q["id"]]
    return visible_q, visible_s, effective


def knockout_flags(schema: dict[str, Any], answers: dict[str, Any]) -> list[dict[str, str]]:
    visible_q, _sections, effective = visibility(schema, answers)
    flags: list[dict[str, str]] = []
    for s in schema["sections"]:
        for q in s["items"]:
            rule = q.get("knockout")
            if not rule or q["id"] not in visible_q:
                continue
            a = comparable(q, effective.get(q["id"]))
            if a is not None and evaluate(rule["op"], rule.get("value"), a):
                flags.append({"questionId": q["id"], "label": rule["label"]})
    return flags


__all__ = ["comparable", "evaluate", "knockout_flags", "visibility"]
