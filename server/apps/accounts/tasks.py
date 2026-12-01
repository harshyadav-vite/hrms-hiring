"""Celery tasks of accounts. Names are explicit so the schedule and the JobRun match."""

from __future__ import annotations

from apps.accounts.services import users
from core.jobs import hrms_task, tracked_job


@hrms_task(queue="beat", name="accounts.deactivate_dormant")
@tracked_job("accounts.deactivate_dormant")
def deactivate_dormant() -> dict:
    """Deactivate accounts unused for 90 days (C05). Technical admins are exempt."""
    return users.deactivate_dormant_users()
