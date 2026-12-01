"""Job post state machine and helpers (CONTRACTS 5.2). Extended in the next checkpoint."""

from __future__ import annotations

from django.db import connection
from django.db.models import F

from apps.jobs.models import JobPost
from core.errors import NotFound


def increment_hired_count(job_post_id) -> int:
    """Add one to ``hired_count`` under a row lock; returns the new count. Called by
    ``move_stage`` when an application reaches Hired. Call inside ``atomic()``."""
    if not connection.in_atomic_block:
        raise RuntimeError("increment_hired_count() must run inside transaction.atomic()")
    try:
        job = JobPost.objects.select_for_update().get(pk=job_post_id)
    except JobPost.DoesNotExist:
        raise NotFound("We could not find that job.") from None
    JobPost.objects.filter(pk=job.pk).update(hired_count=F("hired_count") + 1)
    return job.hired_count + 1
