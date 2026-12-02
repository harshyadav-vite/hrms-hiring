"""Manual stage moves, reject (with optional email) and restore (U16).

Every stage change goes through the kernel: ``lock_application`` -> our gate checks ->
``move_stage``. Nothing here writes ``Application.stage``. Each function is safe to run twice: the
second run finds the application where the first left it and raises the kernel's 409.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db import transaction

from apps.applications.kernel import CLOSED_STAGES, is_custom_stage, lock_application, move_stage
from apps.applications.models import Application
from apps.applications.scoping import get_application_for
from apps.masters.models import RejectionReason
from core.errors import Conflict, ValidationFailed
from core.events import record_event
from core.messaging import send_email

MAX_COMMENT = 500
MANUAL_TARGETS = ("applied", "screening", "shortlisted")


def _refused(detail: str) -> Conflict:
    return Conflict(detail, code="STAGE_TRANSITION_NOT_ALLOWED")


@dataclass
class RejectionEmail:
    """The optional "send rejection email" part of a reject (J06: company-domain copies only)."""

    sender_id: str | None = None
    cc: list[str] = field(default_factory=list)
    bcc: list[str] = field(default_factory=list)


def move_application(ctx, application_id, to_stage: str, *, request=None) -> Application:
    """Screening move: Applied / Screening / Shortlisted / a custom sub-stage (H02)."""
    to_stage = (to_stage or "").strip()
    if to_stage not in MANUAL_TARGETS and not is_custom_stage(to_stage):
        raise _refused(
            "Applications are moved by hand only between Applied, Screening and Shortlisted."
        )
    with transaction.atomic():
        found = get_application_for(ctx, application_id, need="applications.move")
        application = lock_application(found.pk)
        if application.stage not in MANUAL_TARGETS and not is_custom_stage(application.stage):
            raise _refused("This application is past screening, so it cannot be moved by hand.")
        move_stage(
            application=application, to_stage=to_stage, source="manual", ctx=ctx, request=request
        )
    return application


def _rejection_reason(ctx, reason_id) -> RejectionReason:
    try:
        reason = RejectionReason.objects.filter(pk=reason_id, company_id=ctx.company.pk).first()
    except (ValueError, TypeError):
        reason = None
    if reason is None or reason.status != "active":
        raise ValidationFailed(
            "Choose one of the active rejection reasons.",
            field_errors={"rejectionReasonId": ["Choose an active rejection reason."]},
        )
    return reason


def _check_sender(ctx, sender_id) -> str | None:
    if not sender_id:
        return None
    from apps.companies.models import SenderAddress

    ok = SenderAddress.objects.filter(
        pk=sender_id, company_id=ctx.company.pk, status="active"
    ).exists()
    if not ok:
        raise ValidationFailed(
            "Choose one of the company's sender addresses.",
            field_errors={"senderId": ["Choose a sender from the list."]},
        )
    return str(sender_id)


def send_rejection_email(ctx, application: Application, email: RejectionEmail, *, request=None):
    """Queue the ``rejection`` email to the candidate from a company sender (CONTRACTS 4.16)."""
    from apps.companies.services.setup import require_setup_complete

    require_setup_complete(ctx.company)
    sender_id = _check_sender(ctx, email.sender_id)
    candidate = application.candidate
    return send_email(
        company_id=ctx.company.pk,
        email_type="rejection",
        to=[candidate.email],
        cc=email.cc,
        bcc=email.bcc,
        sender_id=sender_id,
        context={
            "candidate_name": candidate.full_name,
            "job_title": application.job_post.title,
            "application_number": application.number,
        },
        application_id=application.pk,
        candidate_id=candidate.pk,
        triggered_by=ctx.actor,
        request=request,
    )


def reject_application(
    ctx,
    application_id,
    *,
    reason_id,
    comment: str = "",
    email: RejectionEmail | None = None,
    request=None,
) -> Application:
    """Reject an open application with a reason from the master list, optionally emailing the
    candidate. From a closed stage (hired, withdrawn, offer declined, already rejected) it is
    ``STAGE_TRANSITION_NOT_ALLOWED``."""
    comment = " ".join((comment or "").split())[:MAX_COMMENT]
    with transaction.atomic():
        found = get_application_for(ctx, application_id, need="applications.reject")
        application = lock_application(found.pk)
        if application.stage in CLOSED_STAGES:
            raise _refused("This application is closed, so it cannot be rejected.")
        reason = _rejection_reason(ctx, reason_id)
        text = f"{reason.label}: {comment}" if comment else reason.label
        move_stage(
            application=application,
            to_stage="rejected",
            source="manual",
            ctx=ctx,
            reason=text,
            request=request,
            rejection_reason=reason,
        )
        if email is not None:
            message = send_rejection_email(ctx, application, email, request=request)
            record_event(
                event_type="applications.application.rejection_emailed",
                actor=ctx.actor,
                company=ctx.company,
                subject=application,
                request=request,
                source=ctx.source,
                payload={"messageId": str(message.pk)},
            )
    return application


def restore_application(ctx, application_id, *, reason: str, request=None) -> Application:
    """HR admin brings a rejected application back to where it was (AS-23)."""
    reason = " ".join((reason or "").split())[:MAX_COMMENT]
    if not reason:
        raise ValidationFailed(
            "Give the reason for restoring.", field_errors={"reason": ["Enter the reason."]}
        )
    with transaction.atomic():
        found = get_application_for(ctx, application_id, need="applications.restore")
        application = lock_application(found.pk)
        if application.stage != "rejected":
            raise _refused("Only a rejected application can be restored.")
        move_stage(
            application=application,
            to_stage=application.stage_before_rejection,
            source="restore",
            ctx=ctx,
            reason=reason,
            request=request,
        )
    return application
