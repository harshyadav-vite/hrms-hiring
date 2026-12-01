"""Technical admin actions on failed background jobs: retry and resolve.

Both are state changes under ``select_for_update`` and both refuse a second run:
retry twice while the first retry is still pending -> ``RETRY_PENDING``; resolve twice ->
``ALREADY_RESOLVED``. A retry re-enqueues the same task with the same arguments (the stored copy is
redacted, so a job whose arguments held a secret cannot be retried from here and must be started
again from its screen).
"""

from __future__ import annotations

import json

from celery import current_app
from django.db import transaction
from django.utils import timezone

from apps.ops.selectors import RETRY_PENDING_FOR, failed_job_status
from core.errors import NotFound, StateNotAllowed
from core.events import record_event
from core.logging import REDACTED
from core.models import FailedJob


def _locked(job_id) -> FailedJob:
    job = FailedJob.objects.select_for_update().filter(pk=job_id).first()
    if job is None:
        raise NotFound("We could not find that failed job.")
    return job


def retry_failed_job(job_id, *, actor, request=None) -> FailedJob:
    with transaction.atomic():
        job = _locked(job_id)
        status = failed_job_status(job)
        if status == "resolved":
            raise StateNotAllowed("This failed job is already resolved.", code="ALREADY_RESOLVED")
        if status == "retry_pending":
            minutes = int(RETRY_PENDING_FOR.total_seconds() // 60)
            raise StateNotAllowed(
                f"This job was retried a moment ago. Wait {minutes} minutes for the result "
                "before retrying again.",
                code="RETRY_PENDING",
            )
        task = current_app.tasks.get(job.task_name)
        if task is None:
            raise StateNotAllowed(
                "That task no longer exists in this version of the app.", code="TASK_UNKNOWN"
            )
        payload = job.args or {}
        if REDACTED in json.dumps(payload, default=str):
            raise StateNotAllowed(
                "This job's arguments contained secrets and were not kept, so it cannot be "
                "retried from here. Start the action again from its screen.",
                code="ARGS_REDACTED",
            )
        args, kwargs = list(payload.get("args") or []), dict(payload.get("kwargs") or {})
        job.retried_at = timezone.now()
        job.updated_by = actor
        job.save(update_fields=["retried_at", "updated_by", "updated_at"])
        record_event(
            event_type="ops.failed_job.retried",
            actor=actor,
            subject=job,
            request=request,
            payload={"task_name": job.task_name, "task_id": job.task_id},
        )
        queue = getattr(task, "queue", None) or "default"
        transaction.on_commit(lambda: task.apply_async(args=args, kwargs=kwargs, queue=queue))
    return job


def resolve_failed_job(job_id, *, actor, reason: str, request=None) -> FailedJob:
    with transaction.atomic():
        job = _locked(job_id)
        if job.resolved_at is not None:
            raise StateNotAllowed("This failed job is already resolved.", code="ALREADY_RESOLVED")
        job.resolved_at = timezone.now()
        job.updated_by = actor
        job.save(update_fields=["resolved_at", "updated_by", "updated_at"])
        record_event(
            event_type="ops.failed_job.resolved",
            actor=actor,
            subject=job,
            request=request,
            payload={"task_name": job.task_name, "reason": reason},
        )
    return job
