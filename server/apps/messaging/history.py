"""Send log and (i) history: the read side over ``OutboundMessage`` (CONTRACTS 8.3).

``apps.messaging.selectors`` re-exports ``recent_sends`` from here for other units.
"""

from __future__ import annotations

import datetime as dt
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db.models import Count, Max, Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.applications.scoping import visible_applications
from apps.messaging.merge_fields import TYPE_LABELS
from apps.messaging.redaction import (
    body_is_hidden,
    mask_emails_in_text,
    redact_body,
    redact_subject,
)
from apps.messaging.rules import resend_block_reason, secret_types
from apps.messaging.sanitizer import sanitize_html
from core.errors import NotFound
from core.filters import DateRangeFilter, EnumFilter, FilterSpec, apply_filters
from core.masking import mask_email
from core.messaging import EMAIL_TYPES
from core.models import OutboundMessage

LIVE_STATES = (
    OutboundMessage.STATE_QUEUED,
    OutboundMessage.STATE_SENDING,
    OutboundMessage.STATE_SENT,
)  # a failed message never reached the candidate, so it does not count as "already sent"
HISTORY_LIMIT = 200
SUMMARY_MAX_IDS = 500

LOG_FILTERS = FilterSpec(
    fields={
        "state": EnumFilter("state", choices=tuple(s for s, _ in OutboundMessage.STATES)),
        "emailType": EnumFilter("email_type", choices=tuple(EMAIL_TYPES)),
        "channel": EnumFilter("channel", choices=("email", "whatsapp")),
        "queuedAt": DateRangeFilter("queued_at"),
    },
    search=[],  # see ``filtered_log``: recipients are never searchable (masked for most viewers)
    sort={
        "queuedAt": "queued_at",
        "sentAt": "sent_at",
        "emailType": "email_type",
        "state": "state",
        "attempts": "attempts",
    },
    default_sort="-queued_at",
)


def type_label(email_type: str) -> str:
    return TYPE_LABELS.get(email_type, email_type.replace("_", " ").capitalize())


def triggered_by_name(message: OutboundMessage) -> str:
    user = message.triggered_by if message.triggered_by_id else None
    return (user.full_name or user.email) if user else "System"


def can_see_contact(ctx) -> bool:
    return ctx.has("applications.contact.view")


def _addresses(values, *, unmask: bool) -> list[str]:
    return [a if unmask else mask_email(a) for a in (values or [])]


def log_queryset(company):
    return OutboundMessage.objects.filter(company=company).select_related("triggered_by")


def filtered_log(qs, params):
    """Filters, sort and search over the log. Search looks in the sender, and in the subject of
    messages that hold no secret (a code or link in a subject must not be findable)."""
    qs = apply_filters(qs, params, LOG_FILTERS)
    raw = (params.get("search") or "").strip()[:100]
    for word in raw.split()[:5]:  # every word must match somewhere
        qs = qs.filter(
            Q(from_email__icontains=word)
            | (Q(subject__icontains=word) & ~Q(email_type__in=secret_types()))
        )
    return qs


def row_payload(message: OutboundMessage, *, unmask: bool) -> dict:
    """One line of the send log. Recipients are masked unless the viewer may see contact details;
    the subject of a message that carries a code has its digits hidden."""
    return {
        "id": str(message.id),
        "queued_at": message.queued_at,
        "sent_at": message.sent_at,
        "email_type": message.email_type,
        "type_label": type_label(message.email_type),
        "to": _addresses(message.to, unmask=unmask),
        "subject": redact_subject(message.email_type, message.subject),
        "from_email": message.from_email,
        "triggered_by": triggered_by_name(message),
        "state": message.state,
        "attempts": message.attempts,
        "channel": message.channel,
    }


def detail_payload(message: OutboundMessage, *, unmask: bool, can_resend: bool) -> dict:
    """The message dialog. The body is redacted (``redaction``) then sanitised; attachments are
    names and document ids (the viewer fetches them through the audited document endpoints)."""
    block = resend_block_reason(message)
    return {
        **row_payload(message, unmask=unmask),
        "from_name": message.from_name,
        "cc": _addresses(message.cc, unmask=unmask),
        "bcc": _addresses(message.bcc, unmask=unmask),
        "body_html": sanitize_html(redact_body(message.email_type, message.body_html)),
        "body_hidden": body_is_hidden(message.email_type),
        "attachments": [
            {"document_id": a.get("document_id"), "filename": a.get("filename") or "Attachment"}
            for a in (message.attachments or [])
        ],
        "error_code": message.error_code,
        "error": message.error if unmask else mask_emails_in_text(message.error),
        "application_id": str(message.application_id) if message.application_id else None,
        "can_resend": can_resend and block is None,
        "resend_blocked_reason": block,
    }


def get_message_for(ctx, message_id) -> OutboundMessage:
    """A message the viewer may open: any message of the company for ``messages.log.view``; for a
    ``messages.history.view`` holder only one of an application they can see. Else 404."""
    try:
        message = log_queryset(ctx.company).filter(pk=message_id).first()
    except (ValueError, TypeError, ValidationError):  # malformed id
        message = None
    if message is None:
        raise NotFound("We could not find that message.")
    if ctx.has("messages.log.view"):
        return message
    if (
        ctx.has("messages.history.view")
        and message.application_id
        and visible_applications(ctx, need="messages.history.view")
        .filter(pk=message.application_id)
        .exists()
    ):
        return message
    raise NotFound("We could not find that message.")


def application_history(company, application_id, email_type: str | None) -> dict:
    """``GET applications/<id>/messages``: newest first, every channel, system and manual alike."""
    qs = log_queryset(company).filter(application_id=application_id)
    if email_type:
        qs = qs.filter(email_type=email_type)
    rows = qs.order_by("-queued_at", "-id")[:HISTORY_LIMIT]
    return {
        "results": [
            {
                "id": str(m.id),
                "queued_at": m.queued_at,
                "sent_at": m.sent_at,
                "email_type": m.email_type,
                "type_label": type_label(m.email_type),
                "subject": redact_subject(m.email_type, m.subject),
                "from_email": m.from_email,
                "triggered_by": triggered_by_name(m),
                "state": m.state,
                "channel": m.channel,
            }
            for m in rows
        ]
    }


def recent_sends(application_ids, email_type: str, hours: int = 24) -> set[UUID]:
    """Applications (of the ids given) that were sent or queued this email type within ``hours``.

    For other units' server-side repeat-send checks (J09). The caller has already scoped the ids to
    applications the user may see. A failed message does not count.
    """
    ids = list(application_ids)
    if not ids:
        return set()
    cutoff = timezone.now() - dt.timedelta(hours=hours)
    return set(
        OutboundMessage.objects.filter(
            application_id__in=ids, email_type=email_type, state__in=LIVE_STATES
        )
        .filter(Q(sent_at__gte=cutoff) | Q(sent_at__isnull=True, queued_at__gte=cutoff))
        .values_list("application_id", flat=True)
        .distinct()
    )


def summary(ctx, application_ids, email_type: str | None) -> dict:
    """``POST messages/summary`` (CONTRACTS 8.3). Ids the viewer cannot see are dropped and counted
    in ``notVisible``; if none can be seen it is a 404 (nothing about them is revealed)."""
    wanted = list(dict.fromkeys(application_ids))
    visible = {
        a.pk: a
        for a in visible_applications(ctx, need="messages.history.view")
        .filter(pk__in=wanted)
        .select_related("candidate")
    }
    if wanted and not visible:
        raise NotFound("We could not find those applications.")
    sent = OutboundMessage.objects.filter(
        company=ctx.company, application_id__in=list(visible), state__in=LIVE_STATES
    )
    if email_type:
        sent = sent.filter(email_type=email_type)
    by_type = {
        row["email_type"]: row["count"]
        for row in sent.values("email_type").annotate(count=Count("application_id", distinct=True))
    }
    if email_type:
        by_type.setdefault(email_type, 0)  # the label is always available to the caller
    already_sent: list[dict] = []
    if email_type:
        last_sent = (
            sent.order_by()
            .values("application_id")
            .annotate(last=Max(Coalesce("sent_at", "queued_at")))
        )
        for row in last_sent:
            application = visible[row["application_id"]]
            already_sent.append(
                {
                    "application_id": str(application.pk),
                    "number": application.number,
                    "candidate_name": application.candidate.full_name,
                    "last_sent_at": row["last"],
                }
            )
        already_sent.sort(key=lambda r: r["number"])
    within = recent_sends(list(visible), email_type) if email_type else set()
    return {
        "total": len(visible),
        "not_visible": len(wanted) - len(visible),
        "by_type": [
            {"email_type": t, "label": type_label(t), "count": n}
            for t, n in sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "already_sent": already_sent,
        "sent_within24h": sorted(str(i) for i in within),
    }
