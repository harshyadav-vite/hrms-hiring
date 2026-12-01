"""Access events on personal data (C12): contact viewed, compensation unmasked."""

from __future__ import annotations

from apps.applications.models import Answer
from apps.applications.scoping import get_application_for
from apps.applications.selectors import COMPENSATION_KEY, CONTACT_KEY, Viewer
from core.errors import ValidationFailed
from core.events import record_event

MIN_REASON = 5
MAX_REASON = 500


def record_contact_viewed(ctx, application, viewer: Viewer, *, request=None) -> bool:
    """One ``pii.contact_viewed`` event when this viewer sees the applicant's contact unmasked
    (opening the detail). Never one per list row. Returns whether an event was written."""
    if not viewer.can(application.job_post, CONTACT_KEY):
        return False
    record_event(
        event_type="pii.contact_viewed",
        actor=ctx.actor,
        company=ctx.company,
        subject=application,
        request=request,
        source=ctx.source,
        payload={"fields": ["email", "phone"], "number": application.number},
    )
    return True


def clean_reason(raw: str | None) -> str:
    reason = " ".join((raw or "").split())
    if len(reason) < MIN_REASON:
        raise ValidationFailed(
            f"Give a reason of at least {MIN_REASON} characters.",
            field_errors={"reason": [f"Give a reason of at least {MIN_REASON} characters."]},
        )
    return reason[:MAX_REASON]


def unmask_compensation(ctx, application_id, reason: str, *, request=None) -> dict:
    """Decrypt this application's compensation answers for a viewer who holds
    ``applications.compensation.view`` and typed a reason (C12). The only place that decrypts
    them for a person; records ``pii.compensation_unmasked`` with the reason."""
    reason = clean_reason(reason)
    application = get_application_for(ctx, application_id, need=COMPENSATION_KEY)
    rows = list(Answer.objects.filter(application=application, sensitive=True))
    answers = {row.question_id: row.get_value(can_view_sensitive=True) for row in rows}
    record_event(
        event_type="pii.compensation_unmasked",
        actor=ctx.actor,
        company=ctx.company,
        subject=application,
        request=request,
        source=ctx.source,
        payload={
            "reason": reason,
            "question_ids": sorted(answers),
            "number": application.number,
        },
    )
    return {"answers": answers}
