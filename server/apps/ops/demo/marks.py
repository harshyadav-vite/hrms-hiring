"""Which rows are demo rows, without a new table (brief U29, C1).

After each top-level row is made the seeder writes one event ``ops.demo.created`` whose subject is
the row. ``remove_demo`` reads those events; the event log is append-only, so the trail survives a
removal: every removal writes ``ops.demo.removed`` (one per row) and, once per run,
``ops.demo.run_removed``. The number of finished removals is the *generation*: after a removal the
next seed starts generation 2, whose requisition markers and job links are new (an archived job
cannot be brought back), while users, departments and candidates are reused by their natural key.
"""

from __future__ import annotations

from typing import Any

from core.events import record_event
from core.models import Event

CREATED = "ops.demo.created"
REMOVED = "ops.demo.removed"
RUN_REMOVED = "ops.demo.run_removed"


def model_label(obj_or_model: Any) -> str:
    meta = obj_or_model._meta
    return f"{meta.app_label}.{meta.model_name}"


def generation() -> int:
    """1 on a fresh database; one more for every completed ``remove_demo`` run."""
    return 1 + Event.objects.filter(event_type=RUN_REMOVED).count()


def mark_created(obj: Any, *, company, key: str, source: str = "system") -> None:
    """Record that ``obj`` is demo data. Raises if the event could not be written, because an
    unmarked demo row could never be taken out again."""
    record_event(
        event_type=CREATED,
        company=company,
        subject=obj,
        payload={"key": key, "generation": generation()},
        source=source,
    )
    if not Event.objects.filter(
        event_type=CREATED, subject_type=model_label(obj), subject_id=obj.pk
    ).exists():
        raise RuntimeError(f"The demo marker for {model_label(obj)} {key} could not be written.")


def mark_removed(obj: Any, *, company, how: str) -> None:
    record_event(
        event_type=REMOVED,
        company=company,
        subject=obj,
        payload={"how": how},
        source="system",
    )


def created_ids(label: str, company=None) -> set:
    """Ids of every row of ``label`` that was ever seeded as demo data."""
    qs = Event.objects.filter(event_type=CREATED, subject_type=label)
    if company is not None:
        qs = qs.filter(company_id=getattr(company, "pk", company))
    return set(qs.values_list("subject_id", flat=True))


def alive_ids(label: str, company=None) -> set:
    """Demo rows of ``label`` whose latest event is "created": seeded and not removed since (a
    re-seed that brings a row back writes a new ``created`` event)."""
    qs = Event.objects.filter(event_type__in=(CREATED, REMOVED), subject_type=label)
    if company is not None:
        qs = qs.filter(company_id=getattr(company, "pk", company))
    last: dict = {}
    for subject_id, event_type in qs.order_by("occurred_at", "id").values_list(
        "subject_id", "event_type"
    ):
        last[subject_id] = event_type
    return {sid for sid, kind in last.items() if kind == CREATED}


def is_demo(obj: Any) -> bool:
    return obj.pk in created_ids(model_label(obj))
