"""Celery tasks of candidates. Names are explicit so the schedule and the JobRun match."""

from __future__ import annotations

from apps.candidates.services.uploads import purge_pending_uploads
from core.jobs import hrms_task, tracked_job


@hrms_task(queue="beat", name="candidates.purge_pending_uploads")
@tracked_job("candidates.purge_pending_uploads")
def purge_pending_uploads_task() -> dict:
    """Delete apply-form uploads nobody submitted within 24 hours (M2)."""
    return purge_pending_uploads(older_than_hours=24)
