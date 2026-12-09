"""Background jobs (CONTRACTS section 4.15).

* ``hrms_task``         base task: retries with backoff, ids-only arguments, request id propagation
* ``enqueue_on_commit`` enqueue only once the surrounding transaction has committed
* ``tracked_job``       one ``JobRun`` row per run (visible on the System health screen)
* ``Schedule``          what an app's ``schedules.py`` exports; ``sync_beat_schedules`` upserts it
* a ``task_failure`` handler writes a ``FailedJob`` and tells the technical admins

Tasks take ids, re-fetch rows and call a service; every task must be safe to run twice.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import structlog
from celery import shared_task
from celery.signals import before_task_publish, task_failure, task_postrun, task_prerun
from django.db import transaction
from django.utils import timezone

from core.logging import redact
from core.models import FailedJob, JobRun

log = structlog.get_logger("hrms.jobs")

REQUEST_ID_HEADER = "x_request_id"


@dataclass(frozen=True)
class Schedule:
    """A periodic job an app wants. ``crontab`` is 5 fields read in IST; or ``every_seconds``."""

    name: str  # "<app>.<job>"
    task: str  # registered Celery task name
    crontab: str | None = None
    every_seconds: int | None = None
    queue: str = "beat"
    description: str = ""  # who notices if it stops

    def __post_init__(self) -> None:
        if (self.crontab is None) == (self.every_seconds is None):
            raise ValueError(f"Schedule {self.name}: give exactly one of crontab or every_seconds")
        if self.crontab is not None and len(self.crontab.split()) != 5:
            raise ValueError(f"Schedule {self.name}: crontab needs 5 fields, got '{self.crontab}'")


def hrms_task(
    *, queue: str = "default", max_retries: int = 5, retry_backoff: bool | int = True, **options
):
    """Decorator for every task: ``@hrms_task(queue="heavy")``."""

    def decorate(fn: Callable) -> Any:
        return shared_task(
            queue=queue,
            max_retries=max_retries,
            autoretry_for=(Exception,),
            retry_backoff=retry_backoff,
            retry_backoff_max=600,
            retry_jitter=True,
            acks_late=True,
            **options,
        )(fn)

    return decorate


def enqueue_on_commit(task, **kwargs) -> None:
    """``task.delay(**kwargs)`` after the current transaction commits (immediately if none).

    The enqueue is best effort once the data is committed: a broker outage must not turn a
    committed request into a 500 (the client would retry and repeat the write). The failure is
    logged and kept as a ``FailedJob`` (technical admins are told), whose Retry on System health
    sends the task again.
    """

    def publish() -> None:
        try:
            task.delay(**kwargs)
        except Exception as exc:  # noqa: BLE001 - the request already committed
            log.error(
                "job.enqueue_failed",
                task=getattr(task, "name", "unknown"),
                exc_type=type(exc).__name__,
                exc_info=True,
            )
            record_failed_job(sender=task, exception=exc, kwargs=kwargs)

    transaction.on_commit(publish)


def tracked_job(name: str):
    """Record one ``JobRun`` for each call. A dict returned by the function becomes ``counts``."""

    def decorate(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            run = JobRun.objects.create(name=name, started_at=timezone.now(), state="running")
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                run.state = JobRun.STATE_FAILED
                run.error = f"{type(exc).__name__}: {str(exc)[:500]}"
                run.finished_at = timezone.now()
                run.save(update_fields=["state", "error", "finished_at", "updated_at"])
                log.error("job.failed", job=name, exc_info=True)
                raise
            run.state = JobRun.STATE_OK
            run.finished_at = timezone.now()
            if isinstance(result, dict):
                run.counts = result
            run.save(update_fields=["state", "counts", "finished_at", "updated_at"])
            log.info("job.ok", job=name, counts=run.counts)
            return result

        return wrapper

    return decorate


# --- request id propagation ---


@before_task_publish.connect(weak=False)
def _add_request_id_header(headers=None, **_kwargs):
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    if request_id and headers is not None:
        headers[REQUEST_ID_HEADER] = request_id


@task_prerun.connect(weak=False)
def _bind_request_id(task=None, task_id=None, **_kwargs):
    structlog.contextvars.clear_contextvars()
    request_id = getattr(getattr(task, "request", None), REQUEST_ID_HEADER, None)
    bound: dict[str, Any] = {"task": getattr(task, "name", ""), "task_id": task_id}
    if request_id:
        bound["request_id"] = request_id
    structlog.contextvars.bind_contextvars(**bound)


@task_postrun.connect(weak=False)
def _unbind(**_kwargs):
    structlog.contextvars.clear_contextvars()


# --- failed jobs ---


@task_failure.connect(weak=False)
def record_failed_job(sender=None, task_id=None, exception=None, args=None, kwargs=None, **_):
    """Retries are exhausted: keep the failure and notify the technical admins. Never raises."""
    try:
        name = getattr(sender, "name", "") or "unknown"
        row = FailedJob.objects.create(
            task_name=name[:200],
            task_id=str(task_id or "")[:80],
            args=redact({"args": list(args or []), "kwargs": dict(kwargs or {})}),
            error=f"{type(exception).__name__}: {str(exception)[:500]}",
            failed_at=timezone.now(),
        )
        log.error("job.exhausted", task=name, failed_job=str(row.id))
        _notify_technical_admins(name, row)
    except Exception:  # noqa: BLE001
        log.error("job.failed_job_write_failed", exc_info=True)


def _notify_technical_admins(task_name: str, row: FailedJob) -> None:
    from apps.accounts.models import User
    from apps.companies.models import Company
    from core.registries import notifier

    admins = list(
        User.objects.filter(is_technical_admin=True, status="active").values_list("id", flat=True)
    )
    company = Company.objects.filter(status="active").order_by("created_at").first()
    if not admins or company is None:
        return
    notifier.notify(
        company_id=company.id,
        user_ids=admins,
        type="ops.job_failed",
        title="A background job failed",
        body=f"{task_name} failed after its retries. See System health.",
        link="/admin/jobs-runs",
        dedupe_key=f"failed-job:{row.id}",
    )
