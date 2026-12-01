"""Beat schedules owned by core (same shape as every app's ``schedules.py``)."""

from core.jobs import Schedule

SCHEDULES = [
    Schedule(
        name="core.ensure_event_partitions",
        task="core.ensure_event_partitions",
        crontab="0 1 1 * *",
        queue="beat",
        description="Creates the next event-log months. If it stops, events fall into the "
        "DEFAULT partition and later months cannot be created.",
    ),
    Schedule(
        name="core.purge_idempotency",
        task="core.purge_idempotency",
        crontab="30 3 * * *",
        queue="beat",
        description="Deletes idempotency keys older than 24 hours. Harmless if it stops for days.",
    ),
    Schedule(
        name="core.purge_ratecounters",
        task="core.purge_ratecounters",
        crontab="15 * * * *",
        queue="beat",
        description="Deletes expired rate-limit counters. Harmless if it stops for days.",
    ),
    Schedule(
        name="core.purge_import_staging",
        task="core.purge_import_staging",
        crontab="45 3 * * *",
        queue="beat",
        description="Empties parsed rows of import batches older than 30 days. Harmless if it "
        "stops for weeks.",
    ),
    Schedule(
        name="core.requeue_stale_messages",
        task="core.requeue_stale_messages",
        every_seconds=600,
        queue="beat",
        description="Re-enqueues emails still queued after 10 minutes (Redis flushed or worker "
        "down). If it stops, emails can sit unsent.",
    ),
]
