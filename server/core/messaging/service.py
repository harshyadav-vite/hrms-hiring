"""Queueing an email (CONTRACTS section 4.16). Never sends inline: ``deliver_message`` does."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from django.db import IntegrityError, transaction

from core.errors import ValidationFailed
from core.jobs import enqueue_on_commit
from core.messaging.ics import IcsEvent
from core.messaging.rendering import render_email
from core.models import OutboundMessage

EMAIL_TYPES = (
    "otp_code",
    "application_received",
    "interview_invitation",
    "interview_changed",
    "interview_reminder",
    "documents_requested",
    "documents_reupload",
    "documents_reminder",
    "offer_letter",
    "rejection",  # the 10 candidate types (J01), editable per company
    "staff_password_reset",
    "staff_new_device",
    "staff_notification",  # built-in staff types
)

_ADDRESS = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


@dataclass
class Attachment:
    document_id: UUID
    filename: str | None = None


def _clean_addresses(values: Iterable[str], field: str) -> list[str]:
    cleaned = []
    for raw in values or ():
        address = (raw or "").strip()
        if not _ADDRESS.match(address):
            raise ValidationFailed(
                f"'{address}' is not a valid email address.",
                field_errors={field: [f"'{address}' is not a valid email address."]},
            )
        if address.lower() not in [c.lower() for c in cleaned]:
            cleaned.append(address)
    return cleaned


def _check_copy_domains(company, addresses: list[str], field: str) -> None:
    """J06: CC and BCC only to the company's own mail domains."""
    allowed = {d.lower() for d in company.allowed_email_domains}
    for address in addresses:
        if address.rsplit("@", 1)[-1].lower() not in allowed:
            raise ValidationFailed(
                f"{address} is not on a company mail domain, so it cannot be copied.",
                code="CC_DOMAIN_NOT_ALLOWED",
                field_errors={field: ["Only company email addresses can be copied."]},
            )


def send_email(
    *,
    company_id,
    email_type: str,
    to: list[str],
    context: dict,
    sender_id=None,
    cc: Iterable[str] = (),
    bcc: Iterable[str] = (),
    attachments: Iterable[Attachment] = (),
    ics: IcsEvent | None = None,
    application_id=None,
    candidate_id=None,
    recipient_user_id=None,
    triggered_by=None,
    request=None,
    dedupe_key: str | None = None,
) -> OutboundMessage:
    from apps.companies.models import Company

    if email_type not in EMAIL_TYPES:
        raise ValidationFailed(f"Unknown email type '{email_type}'.", code="EMAIL_TYPE_UNKNOWN")
    company = Company.objects.get(pk=company_id)

    if dedupe_key:
        existing = OutboundMessage.objects.filter(company=company, dedupe_key=dedupe_key).first()
        if existing:
            return existing

    recipients = _clean_addresses(to, "to")
    if not recipients:
        raise ValidationFailed(
            "An email needs at least one recipient.", field_errors={"to": ["Required."]}
        )
    cc_list, bcc_list = _clean_addresses(cc, "cc"), _clean_addresses(bcc, "bcc")
    _check_copy_domains(company, cc_list, "cc")
    _check_copy_domains(company, bcc_list, "bcc")

    full_context = {"company_name": company.name, **context}
    subject, html, text = render_email(company.pk, email_type, full_context)
    attachment_rows = [
        {"document_id": str(a.document_id), "filename": a.filename} for a in attachments
    ]
    row = OutboundMessage(
        company=company,
        channel="email",
        email_type=email_type,
        application_id=application_id,
        candidate_id=candidate_id,
        recipient_user_id=recipient_user_id,
        sender_id=sender_id,
        to=recipients,
        cc=cc_list,
        bcc=bcc_list,
        subject=subject,
        body_html=html,
        body_text=text,
        body_hash=hashlib.sha256(f"{subject}\n{html}".encode()).hexdigest(),
        attachments=attachment_rows,
        ics=ics.to_json() if ics else None,
        triggered_by=triggered_by if getattr(triggered_by, "pk", None) else None,
        created_by=triggered_by if getattr(triggered_by, "pk", None) else None,
        dedupe_key=dedupe_key,
    )
    try:
        with transaction.atomic():
            row.save(force_insert=True)
    except IntegrityError:
        if dedupe_key:  # lost a race with the same system send: that one stands
            return OutboundMessage.objects.get(company=company, dedupe_key=dedupe_key)
        raise

    from core.messaging.tasks import deliver_message

    enqueue_on_commit(deliver_message, message_id=str(row.id))
    return row
