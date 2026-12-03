"""Raise a requisition as a draft (no number yet; the number is given at the first submit)."""

from __future__ import annotations

from django.db import transaction

from apps.requisitions.models import Requisition
from apps.requisitions.services._common import (
    clean_fields,
    event_type,
    require_key,
    snap,
)
from core.errors import Forbidden
from core.events import record_event


def create_requisition(ctx, data: dict, *, request=None, import_batch_id=None) -> Requisition:
    """``data`` uses snake_case keys (``role_title``, ``department`` = id, ...). Needs
    ``requisitions.create``. Errors: ``VALIDATION_ERROR`` with ``fieldErrors``."""
    require_key(ctx, "requisitions.create")
    if ctx.actor is None:
        raise Forbidden("A requisition needs a signed-in person to raise it.")
    values = clean_fields(ctx, data)
    with transaction.atomic():
        requisition = Requisition.objects.create(
            company=ctx.company,
            state=Requisition.STATE_DRAFT,
            raised_by=ctx.actor,
            created_by=ctx.actor,
            updated_by=ctx.actor,
            **values,
        )
        payload = {"before": {}, "after": snap(requisition)}
        if import_batch_id:
            payload["import_batch_id"] = str(import_batch_id)
        record_event(
            event_type=event_type("created"),
            actor=ctx.actor,
            company=ctx.company,
            subject=requisition,
            payload=payload,
            request=request,
            source=ctx.source,
        )
    return requisition
