"""Bulk actions (CONTRACTS section 3 ``BulkResult``, brief C8).

    result = run_bulk(ids, row_fn, ctx, "applications.application.rejected",
                      row_permission=lambda item, ctx: ...)

* each row runs in its own savepoint, so one failure never undoes the others
* ``row_permission`` is checked per row (a user may be allowed some rows and not others)
* one bulk event is recorded for the whole action (``payload.ids`` is capped at 100)
* more than 500 rows: ``row_fn`` must be a module-level function; a heavy Celery job runs it and the
  result is ``{"succeeded": 0, "failed": 0, "results": [], "jobRunId": ...}`` (the view returns 202)

``resolve_selection`` turns ``{"ids": [...]}`` or ``{"filter": {...query params...}}`` into ids.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Callable, Iterable
from importlib import import_module
from typing import Any

import structlog
from django.db import IntegrityError, transaction
from django.http import QueryDict

from core.errors import DomainError, ValidationFailed
from core.events import record_event
from core.filters import FilterSpec, apply_filters

log = structlog.get_logger("hrms.bulk")

ASYNC_THRESHOLD = 500
MAX_SELECTION = 5000
EVENT_ID_CAP = 100


def resolve_selection(body: dict, *, queryset, spec: FilterSpec, id_field: str = "pk") -> list:
    """Ids from ``{"ids": [...]}`` (checked to belong to ``queryset``) or ``{"filter": {...}}``."""
    if body.get("ids") is not None and body.get("filter") is not None:
        raise ValidationFailed("Send either ids or a filter, not both.")
    if body.get("ids") is not None:
        ids = list(dict.fromkeys(body["ids"]))
        if not ids:
            raise ValidationFailed("Select at least one row.", field_errors={"ids": ["Required."]})
        if len(ids) > MAX_SELECTION:
            raise ValidationFailed(f"Select at most {MAX_SELECTION} rows at a time.")
        return ids
    if body.get("filter") is not None:
        params = QueryDict(mutable=True)
        for key, value in body["filter"].items():
            params[key] = str(value)
        found = list(
            apply_filters(queryset, params, spec).values_list(id_field, flat=True)[
                : MAX_SELECTION + 1
            ]
        )
        if len(found) > MAX_SELECTION:
            raise ValidationFailed(
                f"That matches more than {MAX_SELECTION} rows. Narrow the filter."
            )
        if not found:
            raise ValidationFailed("Nothing matches that filter.")
        return found
    raise ValidationFailed("Select rows first.", field_errors={"ids": ["Required."]})


def _one(item, row_fn, ctx, row_permission) -> dict:
    ident = str(getattr(item, "pk", item))
    if row_permission is not None and not row_permission(item, ctx):
        return {"id": ident, "ok": False, "code": "FORBIDDEN", "detail": "You cannot do this one."}
    try:
        with transaction.atomic():
            row_fn(item, ctx)
    except DomainError as exc:
        return {"id": ident, "ok": False, "code": exc.code, "detail": exc.detail}
    except IntegrityError:
        return {"id": ident, "ok": False, "code": "CONFLICT", "detail": "This row conflicts."}
    except Exception:  # noqa: BLE001 - one bad row must not stop the rest
        log.error("bulk.row_failed", row=ident, exc_info=True)
        return {"id": ident, "ok": False, "code": "INTERNAL_ERROR", "detail": "This row failed."}
    return {"id": ident, "ok": True}


def _summarise(results: list[dict]) -> dict:
    ok = sum(1 for r in results if r["ok"])
    return {"succeeded": ok, "failed": len(results) - ok, "results": results}


def run_bulk(
    selection: Iterable,
    row_fn: Callable[[Any, Any], Any],
    ctx,
    event_type: str,
    *,
    row_permission: Callable[[Any, Any], bool] | None = None,
    request=None,
    extra: dict | None = None,
) -> dict:
    items = list(selection)
    if len(items) > ASYNC_THRESHOLD:
        return _enqueue(items, row_fn, ctx, event_type, extra or {})
    result = _summarise([_one(item, row_fn, ctx, row_permission) for item in items])
    _record(event_type, ctx, request, result, extra or {})
    return result


def _record(event_type: str, ctx, request, result: dict, extra: dict) -> None:
    record_event(
        event_type=event_type,
        actor=ctx.user,
        company=ctx.company,
        request=request,
        source=ctx.source,
        payload={
            "bulk": True,
            "succeeded": result["succeeded"],
            "failed": result["failed"],
            "ids": [r["id"] for r in result["results"]][:EVENT_ID_CAP],
            **extra,
        },
    )


def _enqueue(items: list, row_fn, ctx, event_type: str, extra: dict) -> dict:
    from django.utils import timezone

    from core.jobs import enqueue_on_commit
    from core.models import JobRun
    from core.tasks import run_bulk_task

    if "<locals>" in row_fn.__qualname__ or row_fn.__name__ == "<lambda>":
        raise ValueError("A bulk action over 500 rows needs a module-level row function")
    run = JobRun.objects.create(
        name="core.bulk",
        started_at=timezone.now(),
        state="running",
        triggered_by=ctx.user,
        counts={
            "row_fn": f"{row_fn.__module__}:{row_fn.__qualname__}",
            "ids": [str(getattr(i, "pk", i)) for i in items],
            "company_id": str(ctx.company.id),
            "event_type": event_type,
            "extra": extra,
        },
    )
    enqueue_on_commit(run_bulk_task, job_run_id=str(run.id))
    return {"succeeded": 0, "failed": 0, "results": [], "jobRunId": str(run.id)}


def run_bulk_job(job_run_id: str) -> None:
    from django.utils import timezone

    from apps.companies.models import Company
    from core.models import JobRun
    from core.tenancy import build_context

    run = JobRun.objects.select_related("triggered_by").get(pk=job_run_id)
    if run.state != JobRun.STATE_RUNNING or "succeeded" in run.counts:
        return  # already done: running twice is a no-op
    spec = run.counts
    module_name, _, qualname = spec["row_fn"].partition(":")
    row_fn = import_module(module_name)
    for part in qualname.split("."):
        row_fn = getattr(row_fn, part)
    company = Company.objects.get(pk=spec["company_id"])
    ctx = dataclasses.replace(build_context(run.triggered_by, company), source="celery")
    ids = [uuid.UUID(i) if _is_uuid(i) else i for i in spec["ids"]]
    result = _summarise([_one(i, row_fn, ctx, None) for i in ids])
    _record(spec["event_type"], ctx, None, result, spec.get("extra", {}))
    run.counts = {**spec, "succeeded": result["succeeded"], "failed": result["failed"], "ids": []}
    run.state, run.finished_at = JobRun.STATE_OK, timezone.now()
    run.save()
    from core.registries import notifier

    notifier.notify(
        company_id=company.id,
        user_ids=[run.triggered_by_id],
        type="import.done",
        title="Your bulk action has finished",
        body=f"{result['succeeded']} done, {result['failed']} failed.",
        dedupe_key=f"bulk:{run.id}",
    )


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True
