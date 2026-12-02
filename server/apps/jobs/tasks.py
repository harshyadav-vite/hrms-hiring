"""Celery tasks of jobs. Names are explicit so the schedule and the JobRun match."""

from __future__ import annotations

from apps.jobs.services.auto_close import auto_close_due_jobs
from core.jobs import hrms_task, tracked_job


@hrms_task(queue="beat", name="jobs.auto_close")
@tracked_job("jobs.auto_close")
def auto_close() -> dict:
    """Close published or paused job posts whose closing date (23:59 IST) has passed."""
    return auto_close_due_jobs()
