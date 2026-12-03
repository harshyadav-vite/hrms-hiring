"""Bulk actions (CONTRACTS section 3 ``BulkResult``, brief C8).

    ids = resolve_selection(body, queryset=scoped_qs, spec=SPEC)
    result = run_bulk(ids, row_fn, ctx, "applications.application.rejected",
                      row_permission=can_reject_row)

* ``resolve_selection`` never trusts client ids: each must be a UUID (else a per-row
  ``VALIDATION_ERROR``) and must be in the caller's already-scoped ``queryset`` (else a per-row
  ``NOT_FOUND``, so another company's ids look exactly like missing ones)
* each row runs in its own savepoint, so one failure never undoes the others
* ``row_permission`` is checked per row, in the request and again in the worker
* one bulk event is recorded for the whole action (``payload.ids`` is capped at 100)
* ``params`` (optional dict, JSON-safe): the action's own inputs, passed to the row function as
  ``row_fn(item, ctx, request=<request or None in a worker>, **params)`` so it can stay module-level
* more than 500 rows: ``row_fn`` and ``row_permission`` must be module-level functions (a worker
  imports them by dotted path); a heavy Celery job runs them and the result is
  ``{"succeeded": 0, "failed": <rejected>, "results": [...], "jobRunId": ...}`` (view: 202)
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


@dataclasses.dataclass(frozen=True)
class Rejected:
    """A selected id that cannot be acted on. It becomes a failed row in the result."""

    id: str
    code: str
    detail: str


def _parse_id(raw: Any):
    try:
        return uuid.UUID(str(raw))
    except (ValueError, AttributeError, TypeError):
        return None


def resolve_selection(body: dict, *, queryset, spec: FilterSpec, id_field: str = "pk") -> list:
    """Ids from ``{"ids": [...]}`` or ``{"filter": {...}}``, in request order, without repeats.

    For ``ids`` the list holds ``uuid.UUID`` for every id found in ``queryset`` and a ``Rejected``
    for the rest (not a UUID: ``VALIDATION_ERROR``; not in the scoped queryset: ``NOT_FOUND``).
    """
    if body.get("ids") is not None and body.get("filter") is not None:
        raise ValidationFailed("Send either ids or a filter, not both.")
    if body.get("ids") is not None:
        raw_ids = body["ids"]
        if not isinstance(raw_ids, list):
            raise ValidationFailed("ids must be a list.", field_errors={"ids": ["Send a list."]})
        raw_ids = list(dict.fromkeys(str(r)[:64] for r in raw_ids))
        if not raw_ids:
            raise ValidationFailed("Select at least one row.", field_errors={"ids": ["Required."]})
        if len(raw_ids) > MAX_SELECTION:
            raise ValidationFailed(f"Select at most {MAX_SELECTION} rows at a time.")
        parsed = {raw: _parse_id(raw) for raw in raw_ids}
        valid = [u for u in parsed.values() if u is not None]
        found = set(queryset.filter(**{f"{id_field}__in": valid}).values_list(id_field, flat=True))
        out: list = []
        for raw, ident in parsed.items():
            if ident is None:
                out.append(Rejected(raw, "VALIDATION_ERROR", "This is not a valid id."))
            elif ident in found:
                out.append(ident)
            else:
                out.append(Rejected(str(ident), "NOT_FOUND", "We could not find this one."))
        return list(dict.fromkeys(out))
    if body.get("filter") is not None:
        params = QueryDict(mutable=True)
        for key, value in body["filter"].items():
            params[key] = str(value)
        matched = apply_filters(queryset, params, spec)
        found_ids = list(matched.values_list(id_field, flat=True)[: MAX_SELECTION + 1])
        if len(found_ids) > MAX_SELECTION:
            raise ValidationFailed(
                f"That matches more than {MAX_SELECTION} rows. Narrow the filter."
            )
        if not found_ids:
            raise ValidationFailed("Nothing matches that filter.")
        return found_ids
    raise ValidationFailed("Select rows first.", field_errors={"ids": ["Required."]})


def _one(item, row_fn, ctx, row_permission, params=None, request=None) -> dict:
    if isinstance(item, Rejected):
        return {"id": item.id, "ok": False, "code": item.code, "detail": item.detail}
    ident = str(getattr(item, "pk", item))
    if row_permission is not None and not row_permission(item, ctx):
        return {"id": ident, "ok": False, "code": "FORBIDDEN", "detail": "You cannot do this one."}
    try:
        with transaction.atomic():
            if params is None:
                row_fn(item, ctx)
            else:  # the action's own inputs; ``request`` is None in a worker
                row_fn(item, ctx, request=request, **params)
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
    params: dict | None = None,
) -> dict:
    items = list(selection)
    actionable = [i for i in items if not isinstance(i, Rejected)]
    if len(actionable) > ASYNC_THRESHOLD:
        return _enqueue(items, row_fn, ctx, event_type, extra or {}, row_permission, params)
    result = _summarise(
        [_one(item, row_fn, ctx, row_permission, params, request) for item in items]
    )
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


def _dotted(fn: Callable, what: str) -> str:
    if "<locals>" in fn.__qualname__ or fn.__name__ == "<lambda>":
        raise ValueError(f"A bulk action over {ASYNC_THRESHOLD} rows needs a module-level {what}")
    return f"{fn.__module__}:{fn.__qualname__}"


def _import_dotted(path: str) -> Callable:
    module_name, _, qualname = path.partition(":")
    target: Any = import_module(module_name)
    for part in qualname.split("."):
        target = getattr(target, part)
    return target


def _enqueue(
    items: list, row_fn, ctx, event_type: str, extra: dict, row_permission, params=None
) -> dict:
    from django.utils import timezone

    from core.jobs import enqueue_on_commit
    from core.models import JobRun
    from core.tasks import run_bulk_task

    spec = {
        "row_fn": _dotted(row_fn, "row function"),
        # The permission check is never dropped for async runs: the worker re-applies it per row.
        "row_permission": _dotted(row_permission, "row_permission") if row_permission else None,
        "ids": [str(i) for i in items if not isinstance(i, Rejected)],
        "rejected": [
            {"id": i.id, "code": i.code, "detail": i.detail}
            for i in items
            if isinstance(i, Rejected)
        ],
        "company_id": str(ctx.company.id),
        "event_type": event_type,
        "extra": extra,
        "params": params,
    }
    run = JobRun.objects.create(
        name="core.bulk",
        started_at=timezone.now(),
        state="running",
        triggered_by=ctx.user,
        counts=spec,
    )
    enqueue_on_commit(run_bulk_task, job_run_id=str(run.id))
    rejected = [
        {"id": r["id"], "ok": False, "code": r["code"], "detail": r["detail"]}
        for r in spec["rejected"]
    ]
    return {"succeeded": 0, "failed": len(rejected), "results": rejected, "jobRunId": str(run.id)}


def run_bulk_job(job_run_id: str) -> None:
    from django.utils import timezone

    from apps.companies.models import Company
    from core.models import JobRun
    from core.tenancy import build_context

    run = JobRun.objects.select_related("triggered_by").get(pk=job_run_id)
    if run.state != JobRun.STATE_RUNNING or "succeeded" in run.counts:
        return  # already done: running twice is a no-op
    spec = run.counts
    company = Company.objects.get(pk=spec["company_id"])
    try:
        # Membership and roles are read again now: access removed since the request applies.
        ctx = dataclasses.replace(build_context(run.triggered_by, company), source="celery")
    except DomainError as exc:
        run.state, run.error, run.finished_at = JobRun.STATE_FAILED, exc.code, timezone.now()
        run.save()
        return
    row_fn = _import_dotted(spec["row_fn"])
    row_permission = _import_dotted(spec["row_permission"]) if spec.get("row_permission") else None
    ids = [uuid.UUID(i) if _parse_id(i) else i for i in spec["ids"]]
    results = [_one(i, row_fn, ctx, row_permission, spec.get("params")) for i in ids]
    results += [
        {"id": r["id"], "ok": False, "code": r["code"], "detail": r["detail"]}
        for r in spec.get("rejected", [])
    ]
    result = _summarise(results)
    _record(spec["event_type"], ctx, None, result, spec.get("extra", {}))
    run.counts = {
        **spec,
        "succeeded": result["succeeded"],
        "failed": result["failed"],
        "ids": [],
        "rejected": [],
    }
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
