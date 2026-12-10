"""Small shared helpers of the document request flow (U22): due dates in IST, the checklist items
of a frozen snapshot, and the candidate's status link."""

from __future__ import annotations

import datetime as dt

from django.utils import timezone

from core.formatting import IST, to_ist

DEFAULT_DUE_DAYS = 7  # I01
REMINDER_DAYS_BEFORE = 2  # H08
OPEN_FOR_CANDIDATE = ("sent", "sent_back")  # states in which the candidate may change items
MB = 1024 * 1024
FILE_TYPE = "file"


def today_ist() -> dt.date:
    return to_ist(timezone.now()).date()


def default_due_date() -> dt.date:
    """Today plus seven calendar days, IST (I01)."""
    return today_ist() + dt.timedelta(days=DEFAULT_DUE_DAYS)


def due_at_for(day: dt.date) -> dt.datetime:
    """The due moment stored on a request: 23:59:59 IST of that date."""
    return dt.datetime.combine(day, dt.time(23, 59, 59), tzinfo=IST)


def due_date_of(due_at: dt.datetime) -> dt.date:
    return to_ist(due_at).date()


def is_overdue(doc_request, now: dt.datetime | None = None) -> bool:
    """Flag only: uploads stay open after the due date. Not overdue once the candidate submitted."""
    if doc_request.state not in OPEN_FOR_CANDIDATE:
        return False
    return (now or timezone.now()) > doc_request.due_at


def questions_of(schema: dict | None) -> list[dict]:
    """Every checklist item of a schema, in order."""
    out: list[dict] = []
    for section in (schema or {}).get("sections") or []:
        out.extend(q for q in section.get("items") or [] if isinstance(q, dict))
    return out


def question_map(schema: dict | None) -> dict[str, dict]:
    return {q["id"]: q for q in questions_of(schema)}


def is_complete(schema: dict | None, states: dict[str, str]) -> bool:
    """Is the request's set fully verified? ``states`` maps item id to submission state (AS-249).

    Every required item must be verified; an optional item must be verified once the candidate has
    supplied it (``uploaded`` or ``needs_reupload``); an optional item left ``waiting`` does not
    block. A checklist with no items is never complete."""
    questions = questions_of(schema)
    if not questions:
        return False
    for q in questions:
        state = states.get(q["id"])
        if state == "verified":
            continue
        if q.get("required") or state in ("uploaded", "needs_reupload"):
            return False
    return True


def file_rules(question: dict) -> tuple[set[str], int, int]:
    """``(accept, max_bytes, max_files)`` of a file item, with the engine's defaults. Used for
    uploads and again at submit, from what is stored."""
    from apps.forms.engine.constants import (
        FILE_KINDS,
        FILE_MAX_FILES_DEFAULT,
        FILE_MAX_MB_DEFAULT,
        FILE_MAX_MB_LIMIT,
    )

    rules = question.get("validation") or {}
    accept = set(rules.get("accept") or FILE_KINDS)
    max_mb = min(float(rules.get("maxSizeMb") or FILE_MAX_MB_DEFAULT), FILE_MAX_MB_LIMIT)
    max_files = int(rules.get("maxFiles") or FILE_MAX_FILES_DEFAULT)
    return accept, int(max_mb * MB), max_files


def status_link(application) -> str:
    """The candidate's status link. One implementation, owned by U20 (``status_links``): it keeps
    an encrypted copy of the token so routine emails never rotate the link. Imported lazily
    because U20 builds it in parallel; tests replace this function."""
    from apps.candidates.status_links import status_link_for

    return status_link_for(application)
