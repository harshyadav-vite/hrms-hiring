"""Messaging tasks. ``deliver_message`` retries with backoff; the requeue task is its safety net."""

from __future__ import annotations

import datetime as dt

from django.utils import timezone

from core.jobs import hrms_task, tracked_job
from core.messaging.delivery import deliver
from core.models import OutboundMessage

STALE_AFTER = dt.timedelta(minutes=10)
STUCK_SENDING_AFTER = dt.timedelta(minutes=30)


@hrms_task(queue="default", max_retries=5, name="core.messaging.deliver_message")
def deliver_message(message_id: str) -> None:
    """Send one queued message. Safe to run twice: the second run finds it no longer queued."""
    deliver(message_id)


@hrms_task(queue="beat", name="core.requeue_stale_messages")
@tracked_job("core.requeue_stale_messages")
def requeue_stale_messages() -> dict:
    """Redis flushed or a worker died: push rows still ``queued`` after 10 minutes back."""
    now = timezone.now()
    # A worker that died after claiming leaves "sending"; give it back after a generous wait.
    reset = OutboundMessage.objects.filter(
        state=OutboundMessage.STATE_SENDING, updated_at__lt=now - STUCK_SENDING_AFTER
    ).update(state=OutboundMessage.STATE_QUEUED)
    stale_ids = list(
        OutboundMessage.objects.filter(
            state=OutboundMessage.STATE_QUEUED, updated_at__lt=now - STALE_AFTER
        ).values_list("id", flat=True)[:500]
    )
    for message_id in stale_ids:
        deliver_message.delay(message_id=str(message_id))
    return {"requeued": len(stale_ids), "reset_sending": reset}
