"""The negotiated salary (U25 C4, plan "Negotiated salary (HR admin only)", H14).

A panel member who sat in a Qualified interview forwards the amount, the basis and an optional
note. Amount and note are stored encrypted. The forwarder's response says only when and by whom;
nothing of the amount ever goes into an event payload, a notification, an email, a log line or any
list. A correction appends a row (``supersedes``) with a reason; the latest counts. Reading is for
``salary.view`` holders (HR admin, technical admin) and writes a ``salary.viewed`` event on
**every** call.
"""

from __future__ import annotations

from django.db import transaction

from apps.applications.kernel import lock_application
from apps.applications.scoping import get_application_for
from apps.interviews import selectors
from apps.interviews.kernel import last_round_no, latest_decision
from apps.interviews.models import SALARY_BASES, Interview, InterviewDecision, NegotiatedSalary
from apps.interviews.textclean import strip_controls
from apps.notifications.selectors import users_with_permission
from apps.notifications.services.notify import notify
from core.errors import Conflict, StateNotAllowed, ValidationFailed
from core.events import record_event

MAX_AMOUNT = 100_000_000_000  # INR; a sanity bound, not a policy
MAX_NOTE = 500
MAX_REASON = 500


def clean_amount(raw) -> int:
    """Whole rupees, as a JSON number or a digit string. Booleans, fractions and zero: refused."""
    message = "Enter the amount in whole rupees."
    if isinstance(raw, bool) or raw is None:
        raise ValidationFailed(message, field_errors={"amount": [message]})
    if isinstance(raw, float):
        if not raw.is_integer():
            raise ValidationFailed(message, field_errors={"amount": [message]})
        raw = int(raw)
    if isinstance(raw, str):
        text = raw.strip().replace(",", "")
        if not text.isascii() or not text.isdigit():
            raise ValidationFailed(message, field_errors={"amount": [message]})
        raw = int(text)
    if not isinstance(raw, int) or raw <= 0 or raw > MAX_AMOUNT:
        raise ValidationFailed(message, field_errors={"amount": [message]})
    return raw


def clean_basis(raw) -> str:
    if raw not in SALARY_BASES:
        raise ValidationFailed(
            "Choose per month, per annum or CTC per annum.",
            field_errors={"basis": ["Choose how the amount is counted."]},
        )
    return raw


def forward_salary(
    ctx,
    interview_id,
    *,
    amount,
    basis,
    note: str = "",
    correction_reason: str = "",
    request=None,
) -> NegotiatedSalary:
    """Returns the new row; callers must reveal only ``created_at`` and the forwarder's name.

    A forwarder never sees the figure, so no answer may tell them whether a guess matches it: the
    missing-reason check comes before any comparison, and "already forwarded" is answered only to
    the person who forwarded the latest figure. Both refusals leave a ``interviews.salary.refused``
    event (no amount, no note).
    """
    refused: tuple[str, Exception] | None = None
    with transaction.atomic():
        found = selectors.get_interview_for(ctx, interview_id, need=selectors.FORWARD_KEY)
        application = lock_application(found.application_id)
        interview = Interview.objects.select_for_update().get(pk=found.pk)
        if not selectors.is_panel_member(ctx, application.job_post):
            # Only the technical admin can get here (the key check passed without a panel seat).
            raise StateNotAllowed(
                "Only a member of this job's panel can forward the negotiated salary."
            )
        if not application.is_open:
            raise StateNotAllowed("This application is closed, so no salary can be forwarded.")
        if interview.state not in ("scheduled", "completed"):
            raise StateNotAllowed(
                f"This interview is {interview.state}, so no salary can be forwarded."
            )
        decision = (
            InterviewDecision.objects.filter(interview=interview, superseded_by__isnull=True)
            .prefetch_related("panel_present")
            .first()
        )
        if (
            decision is None
            or decision.decision != "qualified"
            or ctx.user.pk not in {u.pk for u in decision.panel_present.all()}
        ):
            raise StateNotAllowed(
                "The salary can be forwarded only after you took part in an interview that "
                "was recorded as Qualified."
            )
        newest = latest_decision(application.pk)
        if (
            interview.round_no != last_round_no(application.job_post)
            and newest is not None
            and newest.decision == "not_qualified"
        ):
            raise StateNotAllowed(
                "The candidate was not qualified in a later round, so no salary can be forwarded."
            )
        value = clean_amount(amount)
        kind = clean_basis(basis)
        text = strip_controls(note, keep_newlines=True).strip()[:MAX_NOTE]
        reason = " ".join(strip_controls(correction_reason).split())[:MAX_REASON]

        latest = NegotiatedSalary.objects.filter(
            application=application, superseded_by__isnull=True
        ).first()
        if latest is not None:
            same = (
                latest.amount_enc == str(value)
                and latest.basis == kind
                and (latest.note_enc or "") == text
            )
            if not reason:
                refused = (
                    "reason_required",
                    ValidationFailed(
                        "Say why the figure is being corrected.",
                        field_errors={
                            "correctionReason": ["The reason for the correction is required."]
                        },
                    ),
                )
            elif same and latest.forwarded_by_id == ctx.user.pk:
                refused = (
                    "identical",
                    Conflict(
                        "You have already forwarded this salary. Change something to send a "
                        "correction.",
                        code="CONFLICT",
                    ),
                )
        if refused is None:
            row = NegotiatedSalary.objects.create(
                application=application,
                interview=interview,
                amount_enc=str(value),
                basis=kind,
                note_enc=text or None,
                forwarded_by=ctx.user,
                correction_reason=reason if latest is not None else "",
                supersedes=latest,
                created_by=ctx.actor,
            )
            # No amount, note or basis in the event or the notification (secrecy: HR admin only).
            record_event(
                event_type="interviews.salary.forwarded",
                actor=ctx.actor,
                company=ctx.company,
                subject=row,
                request=request,
                source=ctx.source,
                payload={
                    "application_id": str(application.pk),
                    "interview_id": str(interview.pk),
                    "is_correction": latest is not None,
                },
            )
            notify(
                company_id=ctx.company.pk,
                user_ids=users_with_permission(ctx.company.pk, selectors.SALARY_VIEW_KEY),
                type="salary.forwarded",
                title=(
                    "Negotiated salary corrected"
                    if latest is not None
                    else "Negotiated salary forwarded"
                ),
                body=(
                    f"{application.candidate.full_name} ({application.number}): "
                    f"forwarded by {ctx.user.full_name}. Open the Salary tab to read it."
                ),
                link=f"/c/{ctx.company.slug}/applicants/{application.pk}?tab=salary",
                actor=ctx.actor,
            )
    if refused is not None:
        record_event(
            event_type="interviews.salary.refused",
            actor=ctx.actor,
            company=ctx.company,
            subject_type="interviews.negotiatedsalary",
            subject_id=application.pk,
            request=request,
            source=ctx.source,
            payload={
                "application_id": str(application.pk),
                "interview_id": str(interview.pk),
                "reason": refused[0],
            },
        )
        raise refused[1]
    return row


# --- reading (HR admin and technical admin only) ---------------------------------------------


def salary_entries(ctx, application_id, *, request=None) -> dict:
    """The salary chain of an application, newest first. Records ``salary.viewed`` on every call,
    including one that finds nothing."""
    application = get_application_for(ctx, application_id, need=selectors.SALARY_VIEW_KEY)
    rows = list(
        NegotiatedSalary.objects.filter(application_id=application.pk)
        .select_related("forwarded_by", "interview")
        .order_by("-created_at", "-id")
    )
    superseded = {r.supersedes_id for r in rows if r.supersedes_id}
    entries = [
        {
            "id": str(r.pk),
            "amount": int(r.amount_enc),
            "basis": r.basis,
            "note": r.note_enc or "",
            "interview_id": str(r.interview_id),
            "round_no": r.interview.round_no,
            "forwarded_by": r.forwarded_by.full_name,
            "forwarded_at": selectors.iso(r.created_at),
            "correction_reason": r.correction_reason,
            "is_latest": r.pk not in superseded,
        }
        for r in rows
    ]
    record_event(
        event_type="salary.viewed",
        actor=ctx.actor,
        company=ctx.company,
        subject_type="interviews.negotiatedsalary",
        subject_id=application.pk,
        request=request,
        source=ctx.source,
        payload={"application_id": str(application.pk), "entry_count": len(entries)},
    )
    return {"application_id": str(application.pk), "entries": entries}
