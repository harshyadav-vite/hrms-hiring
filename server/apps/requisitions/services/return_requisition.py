"""Return a submitted requisition to its raiser with a comment."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.requisitions.models import Requisition
from apps.requisitions.notifications import notify_decided
from apps.requisitions.services._common import (
    check_separation_of_duties,
    clean_comment,
    lock_requisition,
    require_key,
    save_and_log,
    snap,
)
from core.errors import StateNotAllowed


def return_requisition(ctx, requisition_id, *, comment: str, request=None) -> Requisition:
    """submitted -> returned. Needs ``requisitions.approve`` and a comment (``VALIDATION_ERROR``
    otherwise). Errors as for approve: ``STATE_NOT_ALLOWED``, ``SELF_APPROVAL_NOT_ALLOWED``."""
    require_key(ctx, "requisitions.approve")
    with transaction.atomic():
        # Look the row up first: a requisition the caller cannot see is 404 before any input check.
        requisition = lock_requisition(ctx, requisition_id)
        comment = clean_comment(comment, required=True)
        if requisition.state != Requisition.STATE_SUBMITTED:
            raise StateNotAllowed(f"A requisition that is {requisition.state} cannot be returned.")
        extra = check_separation_of_duties(ctx, requisition, request, decision="returned")
        before = snap(requisition)
        requisition.state = Requisition.STATE_RETURNED
        requisition.decided_by = ctx.actor
        requisition.decided_at = timezone.now()
        requisition.decision_note = comment
        save_and_log(requisition, ctx, request, "returned", before, comment=comment, **extra)
        notify_decided(ctx, requisition, decision="returned", comment=comment)
        return requisition
