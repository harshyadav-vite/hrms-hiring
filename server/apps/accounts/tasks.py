"""Celery tasks of accounts. Names are explicit so the schedule and the JobRun match."""

from __future__ import annotations

from apps.accounts.services import passwords, users
from core.jobs import hrms_task, tracked_job


@hrms_task(queue="beat", name="accounts.deactivate_dormant")
@tracked_job("accounts.deactivate_dormant")
def deactivate_dormant() -> dict:
    """Deactivate accounts unused for 90 days (C05). Technical admins are exempt."""
    return users.deactivate_dormant_users()


@hrms_task(queue="default", name="accounts.send_password_reset", max_retries=3)
def send_password_reset(email: str, ip: str | None = None) -> bool:
    """Look the email up and mail a reset link if the account exists. Queued for every
    "forgot password" request, known email or not, so the web answer never differs (L2)."""
    return passwords.send_reset_link(email, ip)
