"""Monthly partitions of ``core_event`` (CONTRACTS section 4.8).

Kept free of model imports so the migration can call it. Partition bounds are UTC month starts.
A DEFAULT partition catches anything outside the created months, so an event is never lost; but
a month cannot be created once the DEFAULT partition holds rows in its range (PostgreSQL refuses),
which is why the beat task creates months ahead of time.
"""

from __future__ import annotations

import datetime as dt

import structlog
from django.db import DatabaseError, connection, transaction

log = structlog.get_logger("hrms.events")

PARENT = "core_event"


def month_start(day: dt.date, offset: int = 0) -> dt.date:
    index = day.year * 12 + (day.month - 1) + offset
    return dt.date(index // 12, index % 12 + 1, 1)


def partition_name(start: dt.date) -> str:
    return f"{PARENT}_{start:%Y_%m}"


def add_truncate_guard(table: str) -> None:
    """A statement-level trigger so TRUNCATE is refused like UPDATE and DELETE (the app connects as
    the superuser, so privileges cannot do it). Row triggers do not fire for TRUNCATE."""
    with connection.cursor() as cursor:
        cursor.execute(f"DROP TRIGGER IF EXISTS core_event_no_truncate ON {table}")
        cursor.execute(
            f"CREATE TRIGGER core_event_no_truncate BEFORE TRUNCATE ON {table} "  # noqa: S608
            "FOR EACH STATEMENT EXECUTE FUNCTION core_event_append_only()"
        )


def create_partition(start: dt.date) -> bool:
    """Create the partition for the month beginning ``start``. Returns True when newly created."""
    end = month_start(start, 1)
    name = partition_name(start)
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s)", [name])
        if cursor.fetchone()[0] is not None:
            return False
        cursor.execute(
            f"CREATE TABLE {name} PARTITION OF {PARENT} "  # noqa: S608 - name built from a date
            f"FOR VALUES FROM ('{start:%Y-%m-%d} 00:00:00+00') TO ('{end:%Y-%m-%d} 00:00:00+00')"
        )
    add_truncate_guard(name)
    return True


def ensure_partitions(today: dt.date | None = None, months_ahead: int = 3) -> list[str]:
    """Create the current month and ``months_ahead`` more. Idempotent. Returns the new names."""
    today = today or dt.datetime.now(dt.UTC).date()
    created: list[str] = []
    failures: list[str] = []
    for offset in range(months_ahead + 1):
        start = month_start(today, offset)
        try:
            with transaction.atomic():
                if create_partition(start):
                    created.append(partition_name(start))
        except DatabaseError:
            failures.append(partition_name(start))
            log.error("events.partition_failed", partition=partition_name(start), exc_info=True)
    if failures:
        raise DatabaseError(
            "Could not create event partitions: " + ", ".join(failures)
            + ". The DEFAULT partition probably holds rows for that month."
        )  # fmt: skip
    return created
