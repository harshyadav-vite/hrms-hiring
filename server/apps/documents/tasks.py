"""Celery tasks of documents. Names are explicit so the schedule and the JobRun match."""

from __future__ import annotations

from apps.documents.reminders import send_due_reminders
from core.jobs import hrms_task, tracked_job


@hrms_task(queue="beat", name="documents.due_reminder")
@tracked_job("documents.due_reminder")
def due_reminder() -> dict:
    """Remind candidates whose documents are due in two days (10:00 IST daily)."""
    return send_due_reminders()
