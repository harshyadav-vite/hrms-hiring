"""Submit a draft or returned requisition for approval. The number is given at the first submit."""

from __future__ import annotations

from django.db import transaction

from apps.requisitions.models import Requisition
from apps.requisitions.notifications import notify_awaiting_approval
from apps.requisitions.services._common import (
    lock_requisition,
    require_complete_for_submit,
    require_key,
    require_raiser,
    save_and_log,
    snap,
)
from core.errors import StateNotAllowed
from core.sequences import ist_today, requisition_number

SUBMITTABLE = (Requisition.STATE_DRAFT, Requisition.STATE_RETURNED)


def submit_requisition(ctx, requisition_id, *, request=None) -> Requisition:
    """draft or returned -> submitted. ``STATE_NOT_ALLOWED`` 409 for any other state (so a second
    submit fails and gives no second number). ``VALIDATION_ERROR`` if budget or joining date is
    missing."""
    require_key(ctx, "requisitions.create")
    with transaction.atomic():
        requisition = lock_requisition(ctx, requisition_id)
        require_raiser(ctx, requisition)
        if requisition.state not in SUBMITTABLE:
            raise StateNotAllowed(f"A requisition that is {requisition.state} cannot be submitted.")
        require_complete_for_submit(requisition)
        before = snap(requisition)
        if not requisition.number:
            requisition.number = requisition_number(company_code=ctx.company.code, on=ist_today())
        requisition.state = Requisition.STATE_SUBMITTED
        # A resubmission starts a new round: the earlier decision stays in the history.
        requisition.decided_by = None
        requisition.decided_at = None
        requisition.decision_note = ""
        save_and_log(requisition, ctx, request, "submitted", before)
        notify_awaiting_approval(ctx, requisition)
        return requisition
