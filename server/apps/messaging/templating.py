"""Checking and rendering company email templates (J01).

A company template is HTML plus ``{{ name }}`` placeholders (``placeholders``); no template
language is involved. ``check_source`` is what runs on save, ``render_preview`` renders with sample
values exactly as delivery does.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from apps.messaging import placeholders
from apps.messaging.merge_fields import allowed_keys
from apps.messaging.sanitizer import sanitize_html
from core.errors import ValidationFailed
from core.html_sanitizer import MarkupTooComplex, check_markup, html_to_text, is_blank_html

SUBJECT_MAX = 200
BODY_MAX = 50_000
RENDER_MAX_BYTES = placeholders.OUTPUT_MAX_BYTES  # a rendered email larger than this is refused


@dataclass
class Checked:
    subject: str
    body_html: str
    unknown_variables: list[str]  # always empty now: an unknown placeholder is refused


def _refuse(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(
        "Please correct the highlighted fields.", field_errors={field: [message]}
    )


def check_source(email_type: str, subject: str, body_html: str) -> Checked:
    errors: dict[str, list[str]] = {}
    raw_subject = subject or ""
    # Over the size limits, or not readable: refused outright (SEC-V16-05).
    for field, text in (("subject", raw_subject), ("bodyHtml", body_html or "")):
        try:
            check_markup(text)
        except MarkupTooComplex as exc:
            raise _refuse(field, str(exc)) from exc
    subject = " ".join(html_to_text(raw_subject).split())
    if not subject:
        errors["subject"] = ["This is required."]
    elif len(subject) > SUBJECT_MAX:
        errors["subject"] = [f"Use {SUBJECT_MAX} characters or fewer."]
    body = body_html or ""
    if len(body) > BODY_MAX:
        errors["bodyHtml"] = [f"Use {BODY_MAX:,} characters or fewer."]
    elif is_blank_html(body):
        errors["bodyHtml"] = ["This is required."]
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)

    # The typed text, before and after the markup is cleaned: only text and known placeholders.
    for field, text, is_subject in (
        ("subject", raw_subject, True),
        ("subject", subject, True),
        ("bodyHtml", body, False),
    ):
        problem = placeholders.find_problem(text, email_type, subject=is_subject)
        if problem:
            raise _refuse(field, problem)
    if Counter(placeholders.placeholders_in(subject)) != Counter(
        placeholders.placeholders_in(raw_subject)
    ):
        raise _refuse("subject", "Merge fields must not be split by formatting. Rewrite that part.")
    try:
        clean_body = sanitize_html(body, placeholders=True, strict=True)
    except MarkupTooComplex as exc:
        raise _refuse("bodyHtml", str(exc)) from exc
    problem = placeholders.find_problem(clean_body, email_type)
    if problem:
        raise _refuse("bodyHtml", problem)
    # Cleaning must not assemble or remove a placeholder (``{<i></i>{ name }}``), and a second pass
    # must change nothing.
    if (
        Counter(placeholders.placeholders_in(clean_body))
        != Counter(placeholders.placeholders_in(body))
        or sanitize_html(clean_body, placeholders=True) != clean_body
    ):
        raise _refuse(
            "bodyHtml", "Merge fields must not be split by formatting. Rewrite that part."
        )
    if is_blank_html(clean_body):
        raise _refuse("bodyHtml", "The text is empty once unsafe parts are removed.")
    return Checked(subject=subject, body_html=clean_body, unknown_variables=[])


def render_preview(email_type: str, subject: str, body_html: str, context: dict) -> tuple[str, str]:
    """(subject, sanitised html) for a checked template and a send context. Refuses output over
    the size cap, exactly as delivery does."""
    values = placeholders.build_values(email_type, context)
    html = placeholders.render_html(body_html, email_type, values)
    if len(html.encode()) > RENDER_MAX_BYTES:
        raise _refuse("bodyHtml", "The message is too long once its merge fields are filled in.")
    return placeholders.render_subject(subject, values), sanitize_html(html)


def known_fields(email_type: str) -> set[str]:
    return allowed_keys(email_type)
