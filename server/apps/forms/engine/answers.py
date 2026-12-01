"""validate_answers and clean_answers (CONTRACTS section 7). Pure functions: no Django, no I/O."""

from __future__ import annotations

from typing import Any

from .constants import PARTIAL_SKIPPED
from .logic import visibility
from .rules import EMPTY, process


def visible_question_ids(schema: dict[str, Any], answers: dict[str, Any]) -> set[str]:
    return visibility(schema, answers)[0]


def validate_answers(
    schema: dict[str, Any], answers: dict[str, Any], *, partial: bool = False
) -> dict[str, list[str]]:
    """{questionId: [error codes]} for visible questions only; {} means the answers are fine.

    `partial=True` is for drafts: completeness rules (required, min_rows, min_selected,
    must_be_true) are not reported, every format rule still is. Map codes to text with
    `messages.error_messages`.
    """
    if not isinstance(answers, dict):
        answers = {}
    visible, _sections, _effective = visibility(schema, answers)
    errors: dict[str, list[str]] = {}
    for s in schema["sections"]:
        for q in s["items"]:
            if q["id"] not in visible:
                continue
            codes, _cleaned = process(q, answers.get(q["id"]))
            if partial:
                codes = [c for c in codes if c not in PARTIAL_SKIPPED]
            if codes:
                errors[q["id"]] = codes
    return errors


def clean_answers(schema: dict[str, Any], answers: dict[str, Any]) -> dict[str, Any]:
    """Drop hidden, unknown and empty answers; normalise the rest (trim, E.164 phone, numbers)."""
    if not isinstance(answers, dict):
        return {}
    visible, _sections, _effective = visibility(schema, answers)
    cleaned: dict[str, Any] = {}
    for s in schema["sections"]:
        for q in s["items"]:
            if q["id"] not in visible or q["id"] not in answers:
                continue
            _codes, value = process(q, answers[q["id"]])
            if value is not EMPTY:
                cleaned[q["id"]] = value
    return cleaned
