"""The placeholder engine for company email templates.

A template is HTML plus ``{{ name }}`` placeholders, nothing else. Rendering is one pass of text
substitution: every value is escaped, nothing is evaluated, and a value that itself contains
``{{ x }}`` is just text. No template language (tags, filters, loops, attribute lookups) is
involved, so a company-editable template cannot compute, loop or reach into the context.

* ``build_values(email_type, context)`` turns the send context into the type's merge fields.
  Lists and optional lines are built here, in code, into fixed escaped markup (``items_html``,
  ``where_html``, ``details_html`` ...).
* ``render`` substitutes. ``find_problem`` is the save-time check.
"""

from __future__ import annotations

import re
from html import escape

from apps.messaging.merge_fields import allowed_keys, merge_fields, text_keys

PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
_FORBIDDEN = ("{{", "}}", "{%", "%}", "{#", "#}")
VALUE_MAX = 2000  # longest single value; longer text is cut
ITEMS_MAX = 50
OUTPUT_MAX_BYTES = 200 * 1024
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class PlaceholderError(ValueError):
    """The template text is not allowed; the message names the offending text."""


def placeholders_in(source: str) -> list[str]:
    return [m.group(1) for m in PLACEHOLDER.finditer(source or "")]


def _snippet(text: str, at: int) -> str:
    return text[max(0, at - 12) : at + 24].replace("\n", " ").strip()


def find_problem(source: str, email_type: str, *, subject: bool = False) -> str | None:
    """None if ``source`` is only text and known placeholders; else a sentence naming the problem.
    A subject may use plain-text fields only."""
    allowed = text_keys(email_type) if subject else allowed_keys(email_type)
    for name in placeholders_in(source):
        if name not in allowed:
            where = "a subject" if subject and name in allowed_keys(email_type) else "this email"
            return f"'{{{{ {name} }}}}' cannot be used in {where}."
    rest = PLACEHOLDER.sub("", source or "")
    for token in _FORBIDDEN:
        at = rest.find(token)
        if at != -1:
            return (
                f"Only merge fields such as {{{{ candidate_name }}}} can use double braces. "
                f"Found: {_snippet(rest, at)}"
            )
    return None


# --- values -----------------------------------------------------------------------------------


def _text(value) -> str:
    return _CONTROL.sub("", str(value if value is not None else "")).strip()[:VALUE_MAX]


def _items(context: dict) -> list:
    raw = context.get("items")
    return list(raw)[:ITEMS_MAX] if isinstance(raw, (list, tuple)) else []


def _label_reason(item) -> tuple[str, str]:
    if isinstance(item, dict):
        return _text(item.get("label")), _text(item.get("reason"))
    return _text(item), ""


def _where_html(context: dict) -> str:
    parts = []
    venue, link = _text(context.get("venue")), _text(context.get("meeting_link"))
    if venue:
        parts.append(f"<br><strong>Venue:</strong> {escape(venue)}")
    if link:
        parts.append(
            f'<br><strong>Meeting link:</strong> <a href="{escape(link)}">{escape(link)}</a>'
        )
    return "".join(parts)


def _details_html(context: dict) -> str:
    old_date, old_time = _text(context.get("old_date_long")), _text(context.get("old_time"))
    old = f"{escape(old_date)} at {escape(old_time)} (IST)"
    if _text(context.get("change_kind")) == "cancelled":
        return (
            f"<p>It was planned for {old}. We will contact you if a new interview is arranged.</p>"
        )
    if _text(context.get("change_kind")) == "postponed":
        return (
            f"<p>It was planned for {old}. It has been postponed and we have no new date yet. "
            "We will email you as soon as it is fixed.</p>"
        )
    return (
        f"<p><strong>New date:</strong> {escape(_text(context.get('date_long')))}<br>"
        f"<strong>New time:</strong> {escape(_text(context.get('time')))} (IST)"
        f"{_where_html(context)}</p>"
        f"<p>It was earlier planned for {old}.</p>"
    )


def _reminder(context: dict) -> tuple[str, str]:
    title = _text(context.get("job_title"))
    if _text(context.get("kind")) == "nudge":
        subject = f"Please confirm your interview for {title}"
        intro = (
            f"<p>We have not yet heard whether you can attend your interview for {escape(title)} "
            f"on {escape(_text(context.get('date_long')))} at {escape(_text(context.get('time')))} "
            "(IST).</p><p>Please open your status page and choose Confirm or Cannot attend:</p>"
        )
    else:
        subject = f"Reminder: your interview for {title} is on {_text(context.get('date_long'))}"
        intro = (
            f"<p>This is a reminder about your interview for {escape(title)} at "
            f"{escape(_text(context.get('company_name')))}.</p>"
            f"<p><strong>Date:</strong> {escape(_text(context.get('date_long')))}<br>"
            f"<strong>Time:</strong> {escape(_text(context.get('time')))} (IST)"
            f"{_where_html(context)}</p>"
        )
    return subject, intro


def _signature_html(context: dict) -> str:
    sender, company = _text(context.get("sender_name")), _text(context.get("company_name"))
    return (f"{escape(sender)}<br>" if sender and sender != company else "") + escape(company)


def build_values(email_type: str, context: dict) -> dict[str, str]:
    """``{field: string}`` for every merge field of the type. ``html`` fields are built by code and
    already escaped; every other value is plain text (escaped when it is put into the message)."""
    values: dict[str, str] = {}
    for field in merge_fields(email_type):
        if field.kind == "text":
            values[field.key] = _text(context.get(field.key))
    items = [_label_reason(i) for i in _items(context)]
    values["items_html"] = (
        "<ul>"
        + "".join(
            f"<li><strong>{escape(a)}</strong>: {escape(b)}</li>" if b else f"<li>{escape(a)}</li>"
            for a, b in items
        )
        + "</ul>"
    )
    values["items_text"] = "; ".join(f"{a} ({b})" if b else a for a, b in items)[:VALUE_MAX]
    values["where_html"] = _where_html(context)
    values["details_html"] = _details_html(context)
    values["signature_html"] = _signature_html(context)
    subject, intro = _reminder(context)
    values["reminder_subject"] = _text(subject)
    values["reminder_intro_html"] = intro
    return {k: v for k, v in values.items() if k in allowed_keys(email_type)}


# --- rendering --------------------------------------------------------------------------------


def render_html(source: str, email_type: str, values: dict[str, str]) -> str:
    """One pass. Text fields are escaped, html fields (built above) are inserted as they are."""
    html_fields = {f.key for f in merge_fields(email_type) if f.kind == "html"}

    def put(match: re.Match) -> str:
        name = match.group(1)
        value = values.get(name, "")
        return value if name in html_fields else escape(value)

    return PLACEHOLDER.sub(put, source or "")


def render_subject(source: str, values: dict[str, str]) -> str:
    """Plain text, one line: values are not escaped, line breaks cannot survive."""
    out = PLACEHOLDER.sub(lambda m: values.get(m.group(1), ""), source or "")
    return " ".join(out.split())
