"""Resend a message from the send log (``messages.resend``).

A resend is always a **new** ``OutboundMessage`` made through ``send_email``, with an event that
points at the original. How it is made depends on what the message carries:

* candidate emails (not verification codes): the stored subject and body are sent again exactly as
  they went out, even if the template was edited since (``registrations.replaying``).
* ``staff_password_reset`` (and any message that holds a live token): the stored body is **never**
  replayed. The owning service (``apps.accounts``) makes a fresh single-use link and mails it.
* verification codes and other kinds: refused (``STATE_NOT_ALLOWED``).

A message that is still ``queued`` or ``sending`` cannot be resent.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.messaging.registrations import replaying
from apps.messaging.rules import REGENERATE, contains_secret, resend_block_reason, rule_for
from apps.messaging.sanitizer import sanitize_html
from core.clientip import client_ip
from core.errors import NotFound, StateNotAllowed
from core.events import record_event
from core.messaging import Attachment, IcsEvent, send_email
from core.models import OutboundMessage


def _usable_sender(company, sender_id):
    """The original sender if it is still an active sender of this company, else the default."""
    from apps.companies.selectors import list_senders

    if sender_id and str(sender_id) in {s["id"] for s in list_senders(company)}:
        return sender_id
    return None


def _replay(ctx, original: OutboundMessage, request) -> OutboundMessage:
    if contains_secret(original.email_type):  # belt and braces: never replay a secret
        raise StateNotAllowed("This message holds a one-time secret and cannot be replayed.")
    attachments = [
        Attachment(document_id=a["document_id"], filename=a.get("filename"))
        for a in (original.attachments or [])
        if a.get("document_id")
    ]
    ics = IcsEvent.from_json(original.ics) if original.ics else None
    with replaying(ctx.company.id, original.email_type):
        return send_email(
            company_id=ctx.company.id,
            email_type=original.email_type,
            to=list(original.to),
            cc=list(original.cc or []),
            bcc=list(original.bcc or []),
            context={
                "replay_subject": original.subject,
                # sanitised again: a replay can only ever send allow-listed markup
                "replay_body": sanitize_html(original.body_html),
                "replay_text": original.body_text,
            },
            sender_id=_usable_sender(ctx.company, original.sender_id),
            attachments=attachments,
            ics=ics,
            application_id=original.application_id,
            candidate_id=original.candidate_id,
            recipient_user_id=original.recipient_user_id,
            triggered_by=ctx.user,
            request=request,
        )


def _regenerate_staff_reset(ctx, original: OutboundMessage, request) -> OutboundMessage:
    """A fresh link through the service that owns reset tokens; the old body is not touched."""
    from apps.accounts.models import User
    from apps.accounts.services.passwords import send_reset_link

    user = None
    if original.recipient_user_id:
        user = User.objects.filter(pk=original.recipient_user_id).first()
    if user is None and original.to:
        user = User.objects.filter(email__iexact=original.to[0]).first()
    if user is None or not user.is_active:
        raise StateNotAllowed("That account is not active, so no new reset link can be made.")
    started = timezone.now()
    if not send_reset_link(user.email, client_ip(request) if request is not None else None):
        raise StateNotAllowed("That account is not active, so no new reset link can be made.")
    fresh = (
        OutboundMessage.objects.filter(
            recipient_user_id=user.id, email_type="staff_password_reset", queued_at__gte=started
        )
        .order_by("-queued_at", "-id")
        .first()
    )
    if fresh is None:
        raise StateNotAllowed("The new reset email could not be queued. Try again in a moment.")
    return fresh


# type -> function that makes a fresh secret through the service that owns it
REGENERATORS = {"staff_password_reset": _regenerate_staff_reset}


def resend_message(ctx, message_id, *, request=None) -> OutboundMessage:
    with transaction.atomic():
        original = (
            OutboundMessage.objects.select_for_update()
            .filter(pk=message_id, company=ctx.company)
            .first()
        )
        if original is None:
            raise NotFound("We could not find that message.")
        reason = resend_block_reason(original)
        if reason:
            raise StateNotAllowed(reason)
        if rule_for(original.email_type).resend == REGENERATE:
            regenerate = REGENERATORS.get(original.email_type)
            if regenerate is None:  # declared "regenerate" but no owning service wired: refuse
                raise StateNotAllowed("This kind of email cannot be resent from here.")
            fresh = regenerate(ctx, original, request)
        else:
            fresh = _replay(ctx, original, request)
        record_event(
            event_type="messaging.message.resent",
            company=ctx.company,
            subject=fresh,
            request=request,
            payload={
                "original_id": str(original.id),
                "email_type": original.email_type,
                "subject": original.subject if original.email_type != "otp_code" else "",
                "regenerated": rule_for(original.email_type).resend == REGENERATE,
            },
        )
        return fresh
