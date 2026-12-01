"""Core Celery tasks. Names are explicit so schedules and JobRun names match (``core.<job>``)."""

from __future__ import annotations

from django.utils import timezone

from core.event_partitions import ensure_partitions
from core.idempotency import RETENTION
from core.jobs import hrms_task, tracked_job
from core.models import IdempotencyRecord, RateCounter


@hrms_task(queue="beat", name="core.ensure_event_partitions")
@tracked_job("core.ensure_event_partitions")
def ensure_event_partitions() -> dict:
    created = ensure_partitions(months_ahead=3)
    return {"created": len(created)}


@hrms_task(queue="beat", name="core.purge_idempotency")
@tracked_job("core.purge_idempotency")
def purge_idempotency() -> dict:
    deleted, _ = IdempotencyRecord.objects.filter(
        created_at__lt=timezone.now() - RETENTION
    ).delete()
    return {"deleted": deleted}


@hrms_task(queue="beat", name="core.purge_ratecounters")
@tracked_job("core.purge_ratecounters")
def purge_ratecounters() -> dict:
    deleted, _ = RateCounter.objects.filter(expires_at__lt=timezone.now()).delete()
    return {"deleted": deleted}


from core.messaging import tasks as _messaging_tasks  # noqa: E402,F401  (registers deliver and requeue)
