"""The event log: single writer, plain-language history (CONTRACTS section 4.8).

``record_event`` runs in a savepoint inside the caller's transaction (an event of a rolled-back
change disappears with it) and never raises. Event type names are ``<app>.<entity>.<verb_past>``.
``subject_type`` of a model instance is ``"<app_label>.<model_name>"``, e.g.
``requisitions.requisition``.

Payload convention for edits: ``{**diff_changed(before, after), "reason": "..."}``; ``history_for``
turns ``before``/``after`` into a per-field ``changes`` map for the timeline.
"""

from __future__ import annotations

import contextvars
import datetime as dt
from importlib import import_module
from typing import Any

import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.base_models import json_safe
from core.clientip import client_ip
from core.logging import redact
from core.models import Event

log = structlog.get_logger("hrms.events")

# Set whenever any event is written during the current request (read by the audit safety net).
event_recorded: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "hrms_event_recorded", default=False
)

# Event types that core itself writes (apps add theirs in apps/<x>/events.py LABELS).
CORE_LABELS: dict[str, str] = {
    "document.uploaded": "Uploaded file {filename}",
    "document.viewed": "Viewed file {filename}",
    "document.downloaded": "Downloaded file {filename}",
    "document.printed": "Printed file {filename}",
    "export.downloaded": "Exported {screen} ({row_count} rows)",
    "pii.contact_viewed": "Viewed contact details",
    "pii.compensation_unmasked": "Unmasked compensation answers",
    "salary.viewed": "Viewed negotiated salary",
    "messaging.message.sent": "Email sent: {subject}",
    "messaging.message.failed": "Email failed: {subject}",
    "api.mutation": "Changed data ({method} {path})",
    "import.committed": "Imported {created} {entity}",
    "bulk.completed": "Bulk {action}: {succeeded} done, {failed} failed",
}

_labels_cache: dict[str, str] | None = None


def _all_labels() -> dict[str, str]:
    global _labels_cache
    if _labels_cache is None:
        merged = dict(CORE_LABELS)
        for name in settings.HRMS_APPS:
            module = import_module(f"apps.{name}.events")
            merged.update(getattr(module, "LABELS", {}))
        _labels_cache = merged
    return _labels_cache


def reset_labels_cache() -> None:
    global _labels_cache
    _labels_cache = None


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "?"


def _unwrap(request):
    """The underlying Django request of a DRF request (or the request itself, or None)."""
    return getattr(request, "_request", request) if request is not None else None


def _subject_parts(subject, subject_type, subject_id) -> tuple[str, Any]:
    if subject is not None:
        meta = subject._meta
        return subject_type or f"{meta.app_label}.{meta.model_name}", subject_id or subject.pk
    return subject_type or "", subject_id


def _actor_label(actor, source: str) -> str:
    if actor is not None:
        return (actor.full_name or actor.email)[:200]
    return {
        "celery": "System",
        "system": "System",
        "public": "Candidate",
        "import": "Import",
    }.get(source, "System")


def record_event(
    *,
    event_type: str,
    actor=None,
    company=None,
    subject=None,
    subject_type: str | None = None,
    subject_id=None,
    payload: dict | None = None,
    request=None,
    source: str | None = None,
) -> None:
    """Append one event. Never raises: a failure is logged as ``events.write_failed``."""
    try:
        django_request = _unwrap(request)
        ctx = getattr(django_request, "ctx", None)
        if actor is None:
            candidate = getattr(request, "user", None) or getattr(django_request, "user", None)
            if getattr(candidate, "pk", None):
                actor = candidate
        if actor is None and ctx is not None:
            actor = ctx.user
        if company is None and ctx is not None:
            company = ctx.company
        if source is None:
            source = ctx.source if ctx is not None else ("api" if django_request else "system")

        s_type, s_id = _subject_parts(subject, subject_type, subject_id)
        if company is None and subject is not None and hasattr(subject, "company_id"):
            company_id = subject.company_id
        else:
            company_id = getattr(company, "pk", company)

        extra = frozenset({"amount"}) if "salary" in (s_type + event_type).lower() else frozenset()
        safe_payload = json_safe(redact(payload or {}, extra=extra))

        auth = getattr(request, "auth", None)
        row = Event(
            occurred_at=timezone.now(),
            company_id=company_id,
            actor=actor if getattr(actor, "pk", None) else None,
            actor_label=_actor_label(actor, source),
            event_type=event_type,
            subject_type=s_type[:60],
            subject_id=s_id,
            payload=safe_payload,
            ip=client_ip(django_request) if django_request is not None else None,
            user_agent=(
                django_request.META.get("HTTP_USER_AGENT", "")[:400] if django_request else ""
            ),
            request_id=str(
                getattr(django_request, "request_id", None)
                or structlog.contextvars.get_contextvars().get("request_id", "")
            )[:64],
            session_id=getattr(auth, "session_id", None),
            source=source[:20],
            is_privileged=bool(getattr(actor, "is_technical_admin", False)),
        )
        with transaction.atomic():
            row.save(force_insert=True)
        event_recorded.set(True)
    except Exception:  # noqa: BLE001 - the audit trail must never break the caller
        log.error("events.write_failed", event_type=event_type, exc_info=True)


def describe(event) -> str:
    """One plain-language line for an event row (or a dict with the same keys)."""
    get = event.get if isinstance(event, dict) else lambda k, d=None: getattr(event, k, d)
    event_type = get("event_type", "")
    payload = get("payload", {}) or {}
    template = _all_labels().get(event_type)
    if template is None:
        parts = event_type.split(".")
        entity, verb = (parts[-2], parts[-1]) if len(parts) >= 2 else ("", parts[-1])
        return f"{entity} {verb}".replace("_", " ").strip().capitalize()
    context = _SafeDict({**(payload.get("after") or {}), **payload})
    try:
        return template.format_map(context)
    except (ValueError, IndexError, KeyError, AttributeError):
        return template


def history_for(*, subject_type: str, subject_id, company_id=None, limit: int = 200) -> list[dict]:
    qs = Event.objects.filter(subject_type=subject_type, subject_id=subject_id)
    if company_id is not None:
        qs = qs.filter(company_id=company_id)
    items = []
    for event in qs.order_by("-occurred_at", "-id")[:limit]:
        payload = event.payload or {}
        before, after = payload.get("before"), payload.get("after")
        changes: dict[str, dict] = {}
        if isinstance(before, dict) and isinstance(after, dict):
            for key in {*before, *after}:
                changes[key] = {"before": before.get(key), "after": after.get(key)}
        items.append(
            {
                "id": str(event.id),
                "occurredAt": event.occurred_at.astimezone(dt.UTC)
                .isoformat()
                .replace("+00:00", "Z"),
                "actorLabel": event.actor_label,
                "eventType": event.event_type,
                "summary": describe(event),
                "changes": changes,
            }
        )
    return items
