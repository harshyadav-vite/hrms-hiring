"""Beat tasks of interviews (H08). Clocks only; the services do the work and are safe to run
twice (``dedupe_key`` on every email)."""

from __future__ import annotations

from apps.interviews.services.reminders import send_evening_reminders, send_unconfirmed_nudges
from core.jobs import hrms_task, tracked_job


@hrms_task(queue="beat", name="interviews.evening_reminder")
@tracked_job("interviews.evening_reminder")
def evening_reminder() -> dict:
    return send_evening_reminders()


@hrms_task(queue="beat", name="interviews.unconfirmed_nudge")
@tracked_job("interviews.unconfirmed_nudge")
def unconfirmed_nudge() -> dict:
    return send_unconfirmed_nudges()
