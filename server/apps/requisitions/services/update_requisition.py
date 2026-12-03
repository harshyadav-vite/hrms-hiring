"""Edit a draft or returned requisition. An approved (or closed) one is locked (F02)."""

from __future__ import annotations

from django.db import transaction

from apps.requisitions.models import Requisition
from apps.requisitions.services._common import (
    clean_fields,
    lock_requisition,
    require_key,
    require_raiser,
    save_and_log,
    snap,
)
from core.base_models import check_unchanged
from core.errors import Conflict, StateNotAllowed

EDITABLE_STATES = (Requisition.STATE_DRAFT, Requisition.STATE_RETURNED)


class RequisitionLocked(Conflict):
    code = "REQUISITION_LOCKED"
    title = "This requisition is locked"


def update_requisition(
    ctx, requisition_id, data: dict, *, expected_updated_at=None, request=None
) -> Requisition:
    """Change the fields sent in ``data``. Errors: ``REQUISITION_LOCKED`` 409 (approved or closed:
    raise a new requisition for more openings), ``STATE_NOT_ALLOWED`` 409 (awaiting a decision),
    ``STALE_WRITE`` 409, ``VALIDATION_ERROR`` 400, ``FORBIDDEN`` 403 (not the raiser)."""
    require_key(ctx, "requisitions.create")
    with transaction.atomic():
        requisition = lock_requisition(ctx, requisition_id)
        require_raiser(ctx, requisition)
        if requisition.state in (Requisition.STATE_APPROVED, Requisition.STATE_CLOSED):
            raise RequisitionLocked(
                "An approved requisition is locked. For more openings, raise a new requisition."
            )
        if requisition.state not in EDITABLE_STATES:
            raise StateNotAllowed(
                f"A requisition that is {requisition.state} cannot be edited until it is decided."
            )
        check_unchanged(requisition, expected_updated_at)
        values = clean_fields(ctx, data, current=requisition)
        before = snap(requisition)
        for name, value in values.items():
            setattr(requisition, name, value)
        if snap_changed(requisition, before):
            save_and_log(requisition, ctx, request, "updated", before)
        return requisition


def snap_changed(requisition: Requisition, before: dict) -> bool:
    return snap(requisition) != before
