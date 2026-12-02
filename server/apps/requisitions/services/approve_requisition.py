"""Approve a submitted requisition. Approved means locked (F02)."""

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


def approve_requisition(ctx, requisition_id, *, note: str = "", request=None) -> Requisition:
    """submitted -> approved. Needs ``requisitions.approve``. Errors: ``STATE_NOT_ALLOWED`` 409
    (including a second approve), ``SELF_APPROVAL_NOT_ALLOWED`` 403 (C14; a technical admin may
    override and the override is logged as ``requisitions.requisition.sod_overridden``)."""
    require_key(ctx, "requisitions.approve")
    note = clean_comment(note, required=False, field="note")
    with transaction.atomic():
        requisition = lock_requisition(ctx, requisition_id)
        if requisition.state != Requisition.STATE_SUBMITTED:
            raise StateNotAllowed(f"A requisition that is {requisition.state} cannot be approved.")
        extra = check_separation_of_duties(ctx, requisition, request, decision="approved")
        before = snap(requisition)
        requisition.state = Requisition.STATE_APPROVED
        requisition.decided_by = ctx.actor
        requisition.decided_at = timezone.now()
        requisition.decision_note = note
        save_and_log(requisition, ctx, request, "approved", before, **extra)
        notify_decided(ctx, requisition, decision="approved", comment=note)
        return requisition
