"""Delivering a queued message (CONTRACTS section 4.16, J03, J04, J06, J07).

``deliver`` is idempotent: it claims the row under ``select_for_update`` and only a ``queued``
row is sent, so running it twice (Redis redelivery, the requeue task) sends once. The network call
happens outside the row lock; the result is written back afterwards.

Order of checks: channel, sender, sender domain, dev redirect, then the transport. A refusal is
final (state ``failed`` with a code and an event, nothing sent). A transport error is retried by
the task with backoff; after ``MAX_ATTEMPTS`` the message is marked ``failed``.
"""

from __future__ import annotations

import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core import storage
from core.events import record_event
from core.messaging import registry
from core.messaging.ics import IcsEvent, build_ics
from core.messaging.transports import Envelope, TransportError
from core.models import OutboundMessage

log = structlog.get_logger("hrms.messaging")

MAX_ATTEMPTS = 6  # the first try plus 5 retries (task max_retries=5)

# Nothing is sent for a deactivated company (AS-283) except what keeps a person able to sign in or
# to open the read-only status page: the one-time code and the account-security mails.
SENT_WHEN_COMPANY_INACTIVE = frozenset({"otp_code", "staff_password_reset", "staff_new_device"})


class DeliveryRetry(Exception):
    """Raised after a transport error so the task retries with backoff."""


def _claim(message_id) -> OutboundMessage | None:
    with transaction.atomic():
        message = (
            OutboundMessage.objects.select_for_update()
            .select_related("company")
            .filter(pk=message_id)
            .first()
        )
        if message is None or message.state != OutboundMessage.STATE_QUEUED:
            return None  # already sent, failed, or being sent: running twice is a no-op
        message.state = OutboundMessage.STATE_SENDING
        message.attempts += 1
        message.save(update_fields=["state", "attempts", "updated_at"])
        return message


def _finish(message: OutboundMessage, *, state: str, code: str = "", error: str = "", **extra):
    message.state, message.error_code, message.error = state, code, error[:1000]
    for key, value in extra.items():
        setattr(message, key, value)
    if state in (OutboundMessage.STATE_SENT, OutboundMessage.STATE_FAILED):
        # Final: a registered redactor may overwrite stored text (codes, links). It runs after the
        # envelope was sent, and never on a retry (state queued), so a retry sends the real body.
        for key, value in registry.post_delivery_overrides(message).items():
            if key in ("subject", "body_html", "body_text"):
                setattr(message, key, value)
    message.save()
    if state == OutboundMessage.STATE_SENT:
        record_event(
            event_type="messaging.message.sent",
            company=message.company,
            subject=message,
            source="celery",
            payload={"subject": message.subject, "email_type": message.email_type},
        )
    elif state == OutboundMessage.STATE_FAILED:
        record_event(
            event_type="messaging.message.failed",
            company=message.company,
            subject=message,
            source="celery",
            payload={"subject": message.subject, "email_type": message.email_type, "code": code},
        )


def _domain_allowed(message: OutboundMessage, from_email: str) -> bool:
    domain = from_email.rsplit("@", 1)[-1].lower()
    if domain in {d.lower() for d in message.company.allowed_email_domains}:
        return True
    if not settings.IS_PROD and domain in {d.lower() for d in settings.DEV_EXTRA_SENDER_DOMAINS}:
        log.warning("messaging.dev_sender_domain_exception", domain=domain)  # J04
        return True
    return False


def _attachments(message: OutboundMessage) -> list[tuple[str, bytes, str]]:
    from core.models import Document

    out = []
    for item in message.attachments:
        doc = Document.objects.filter(pk=item["document_id"], company=message.company).first()
        if doc is None:
            continue
        out.append(
            (
                item.get("filename") or doc.original_filename,
                storage.read_bytes(doc),
                doc.content_type,
            )
        )
    return out


def deliver(message_id) -> OutboundMessage | None:
    message = _claim(message_id)
    if message is None:
        return None

    if message.company.status != "active" and message.email_type not in SENT_WHEN_COMPANY_INACTIVE:
        # Deactivated after the message was queued (or while it waited for a retry): final, nothing
        # is sent, and the reason is on the row and in the event (AS-283).
        _finish(
            message,
            state=OutboundMessage.STATE_FAILED,
            code="COMPANY_INACTIVE",
            error="The company was deactivated before this message was sent.",
        )
        return message

    if message.channel != "email":
        channel = registry.get_channel(message.channel)
        result = channel.send(message) if channel else None
        state = result.state if result else "channel_off"
        _finish(message, state=state, code="CHANNEL_OFF", error="This channel is switched off.")
        return message

    credentials = registry.resolve_sender(message.company_id, message.sender_id)
    if credentials is None:
        _finish(
            message,
            state=OutboundMessage.STATE_FAILED,
            code="NO_SENDER",
            error="No sender mailbox is set up for this company.",
        )
        return message
    if not _domain_allowed(message, credentials.from_email):
        _finish(
            message,
            state=OutboundMessage.STATE_FAILED,
            code="SENDER_DOMAIN_NOT_ALLOWED",
            error=f"{credentials.from_email} is not on one of the company's mail domains.",
            from_email=credentials.from_email,
        )
        return message

    to, cc, bcc = list(message.to), list(message.cc), list(message.bcc)
    headers: dict[str, str] = {}
    redirected = None
    if not settings.IS_PROD:
        if settings.DEV_MAIL_REDIRECT_TO:  # J03: nothing reaches a real candidate outside prod
            redirected = {"to": to, "cc": cc, "bcc": bcc}
            headers["X-HRMS-Original-To"] = ", ".join(to)
            to, cc, bcc = [settings.DEV_MAIL_REDIRECT_TO], [], []
        elif settings.MAIL_TRANSPORT == "smtp":
            _finish(
                message,
                state=OutboundMessage.STATE_FAILED,
                code="DEV_REDIRECT_REQUIRED",
                error="Outside production, real SMTP needs DEV_MAIL_REDIRECT_TO to be set.",
                from_email=credentials.from_email,
            )
            return message

    transport = registry.get_transport(settings.MAIL_TRANSPORT, credentials)
    if transport is None:
        _finish(
            message,
            state=OutboundMessage.STATE_FAILED,
            code="NO_TRANSPORT",
            error=f"Mail transport '{settings.MAIL_TRANSPORT}' is not available.",
            from_email=credentials.from_email,
        )
        return message

    ics_bytes, ics_method = None, "REQUEST"
    if message.ics:
        event = IcsEvent.from_json(message.ics)
        ics_bytes = build_ics(event, organizer_email=credentials.from_email)
        ics_method = "CANCEL" if event.cancelled else "REQUEST"
    envelope = Envelope(
        from_email=credentials.from_email,
        from_name=credentials.from_name,
        to=to,
        cc=cc,
        bcc=bcc,
        subject=message.subject,
        html=message.body_html,
        text=message.body_text,
        reply_to=credentials.from_email,  # J07: replies reach the sender's mailbox
        headers=headers,
        attachments=_attachments(message),
        ics=ics_bytes,
        ics_method=ics_method,
    )
    try:
        provider_id = transport.send(envelope)
    except TransportError as exc:
        log.warning("messaging.send_failed", message=str(message.id), attempt=message.attempts)
        final = message.attempts >= MAX_ATTEMPTS
        _finish(
            message,
            state=OutboundMessage.STATE_FAILED if final else OutboundMessage.STATE_QUEUED,
            code="SEND_FAILED",
            error=str(exc),
            from_email=credentials.from_email,
        )
        raise DeliveryRetry(str(exc)) from exc

    append = getattr(transport, "append_to_sent", None)
    if append is not None and credentials.imap:
        try:
            append(envelope.to_mime().message().as_bytes())
        except Exception:  # noqa: BLE001 - a missing Sent copy must not fail a sent email
            log.warning("messaging.sent_copy_failed", message=str(message.id))
    _finish(
        message,
        state=OutboundMessage.STATE_SENT,
        from_email=credentials.from_email,
        from_name=credentials.from_name,
        provider_message_id=str(provider_id or "")[:200],
        sent_at=timezone.now(),
        redirected_to=redirected,
    )
    return message
