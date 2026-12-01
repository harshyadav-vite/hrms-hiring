"""Core Celery tasks. Names are explicit so schedules and JobRun names match (``core.<job>``)."""

from __future__ import annotations

from django.utils import timezone

from core.event_partitions import ensure_partitions
from core.idempotency import RETENTION
from core.jobs import hrms_task, tracked_job
from core.models import IdempotencyRecord, JobRun, RateCounter


@hrms_task(queue="beat", name="core.ensure_event_partitions")
@tracked_job("core.ensure_event_partitions")
def ensure_event_partitions() -> dict:
    created = ensure_partitions(months_ahead=3)
    return {"created": len(created)}


@hrms_task(queue="beat", name="core.purge_idempotency")
@tracked_job("core.purge_idempotency")
def purge_idempotency() -> dict:
    deleted, _ = IdempotencyRecord.objects.filter(
        created_at__lt=timezone.now() - RETENTION
    ).delete()
    return {"deleted": deleted}


@hrms_task(queue="beat", name="core.purge_ratecounters")
@tracked_job("core.purge_ratecounters")
def purge_ratecounters() -> dict:
    deleted, _ = RateCounter.objects.filter(expires_at__lt=timezone.now()).delete()
    return {"deleted": deleted}


IMPORT_STAGING_DAYS = 30


@hrms_task(queue="beat", name="core.purge_import_staging")
@tracked_job("core.purge_import_staging")
def purge_import_staging() -> dict:
    """Empty the parsed source rows of import batches untouched for 30 days (committed or
    abandoned). They are staging copies of an uploaded file, not business records (AS-61); the
    batch itself (who, when, counts) stays."""
    import datetime as dt

    from core.models import ImportBatch

    cutoff = timezone.now() - dt.timedelta(days=IMPORT_STAGING_DAYS)
    purged = ImportBatch.objects.filter(updated_at__lt=cutoff).exclude(rows=[]).update(rows=[])
    return {"purged": purged}


@hrms_task(queue="heavy", name="core.run_export", max_retries=2)
def run_export(job_run_id: str) -> None:
    """Build a large export in a worker: re-run the list view's ``build_rows`` as the requester."""
    from apps.companies.models import Company
    from core.exporter import ExportColumn, join_query, load_view_class, store_export
    from core.tenancy import build_context

    run = JobRun.objects.select_related("triggered_by").get(pk=job_run_id)
    if run.state != JobRun.STATE_RUNNING or run.counts.get("document_id"):
        return  # already finished: running twice is a no-op
    spec = run.counts
    company = Company.objects.get(pk=spec["company_id"])
    ctx = build_context(run.triggered_by, company, source="celery")
    view = load_view_class(spec["view"])()
    if not ctx.has(view.permission):  # the right may have been taken away since the request
        run.state, run.error, run.finished_at = JobRun.STATE_FAILED, "FORBIDDEN", timezone.now()
        run.save()
        return
    wanted = {c.key: c for c in view.columns}
    columns: list[ExportColumn] = [wanted[k] for k in spec["columns"] if k in wanted]
    rows = list(view.build_rows(ctx, join_query(spec["query"], spec.get("secret", ""))))
    store_export(rows=rows, columns=columns, screen=spec["screen"], ctx=ctx, run=run)


@hrms_task(queue="heavy", name="core.run_bulk", max_retries=1)
def run_bulk_task(job_run_id: str) -> None:
    """Run a large bulk action (more than 500 rows) as the requester."""
    from core.bulk import run_bulk_job

    run_bulk_job(job_run_id)


from core.messaging import tasks as _messaging_tasks  # noqa: E402,F401  (registers deliver and requeue)
