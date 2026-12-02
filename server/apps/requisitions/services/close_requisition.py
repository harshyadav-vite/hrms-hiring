"""Close an approved requisition (nothing more will be hired against it)."""

from __future__ import annotations

from django.db import transaction

from apps.requisitions.models import Requisition
from apps.requisitions.services._common import (
    clean_comment,
    lock_requisition,
    require_key,
    save_and_log,
    snap,
)
from core.errors import StateNotAllowed


def close_requisition(ctx, requisition_id, *, comment: str = "", request=None) -> Requisition:
    """approved -> closed. Needs ``requisitions.approve``. ``STATE_NOT_ALLOWED`` 409 otherwise
    (including a second close). The decision note of the approval is kept."""
    require_key(ctx, "requisitions.approve")
    comment = clean_comment(comment, required=False)
    with transaction.atomic():
        requisition = lock_requisition(ctx, requisition_id)
        if requisition.state != Requisition.STATE_APPROVED:
            raise StateNotAllowed(
                f"Only an approved requisition can be closed; this one is {requisition.state}."
            )
        before = snap(requisition)
        requisition.state = Requisition.STATE_CLOSED
        extra = {"comment": comment} if comment else {}
        save_and_log(requisition, ctx, request, "closed", before, **extra)
        return requisition
