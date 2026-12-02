"""Access events on personal data (C12): contact viewed, compensation unmasked."""

from __future__ import annotations

import datetime as dt

from django.utils import timezone

from apps.applications.models import Answer
from apps.applications.scoping import get_application_for
from apps.applications.selectors import COMPENSATION_KEY, CONTACT_KEY, Viewer
from core.errors import ValidationFailed
from core.events import record_event
from core.models import Event

CONTACT_VIEW_WINDOW = dt.timedelta(minutes=10)
MIN_REASON = 5
MAX_REASON = 500


def record_contact_viewed(ctx, application, viewer: Viewer, *, request=None) -> bool:
    """One ``pii.contact_viewed`` event when this viewer sees the applicant's contact unmasked
    (opening the detail). Never one per list row. The same person re-opening the same applicant
    within ``CONTACT_VIEW_WINDOW`` (focus refetches, J/K back and forth) is one opening, not
    another event. Returns whether an event was written."""
    if not viewer.can(application.job_post, CONTACT_KEY):
        return False
    recent = Event.objects.filter(
        event_type="pii.contact_viewed",
        actor_id=getattr(ctx.actor, "pk", None),
        subject_id=application.pk,
        occurred_at__gte=timezone.now() - CONTACT_VIEW_WINDOW,
    ).exists()
    if recent:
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


def record_contact_page(ctx, rows: list[dict], *, screen: str, request=None) -> bool:
    """One ``pii.contact_viewed`` event for a list page or a board load that carried unmasked
    contact (never one per row)."""
    shown = sum(1 for r in rows if not r["contact_masked"])
    if not shown:
        return False
    record_event(
        event_type="pii.contact_viewed",
        actor=ctx.actor,
        company=ctx.company,
        request=request,
        source=ctx.source,
        payload={"fields": ["email", "phone"], "screen": screen, "row_count": shown},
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
