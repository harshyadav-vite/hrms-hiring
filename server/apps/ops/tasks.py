"""Celery tasks of the ops app."""

from __future__ import annotations

from apps.ops.services.run_backup import run_backup
from core.jobs import hrms_task, tracked_job


@hrms_task(queue="heavy", name="ops.nightly_backup", max_retries=2)
@tracked_job("ops.nightly_backup")
def nightly_backup() -> dict:
    """02:00 IST: encrypted ``pg_dump`` to ``BACKUP_DIR`` (B03). The JobRun counts hold the file
    name, size, sha256 and duration. After the retries a FailedJob is written and the technical
    admins are notified."""
    return run_backup()
