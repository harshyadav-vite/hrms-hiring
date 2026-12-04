"""Bulk slot arithmetic (H04). A pure function: no database, no clock.

Slot length equals the gap, so slot *i* starts where slot *i-1* ended. An optional break window
``[break_start, break_end)`` is skipped: a slot that would start inside the break, or that would run
into it, starts at ``break_end`` instead (and the next slot follows that one by one gap).

IST has no daylight saving (D03), so all arithmetic is plain wall-clock minutes on one calendar day
and the result is made timezone-aware with ``Asia/Kolkata`` at the end.
"""

from __future__ import annotations

import datetime as dt

from core.errors import ValidationFailed
from core.formatting import IST

MIN_GAP, MAX_GAP = 5, 240


def _minutes(value: dt.time) -> int:
    return value.hour * 60 + value.minute


def compute_slots(
    *,
    date: dt.date,
    first_slot: dt.time,
    gap_minutes: int,
    count: int,
    break_start: dt.time | None = None,
    break_end: dt.time | None = None,
) -> list[dt.datetime]:
    """``count`` slot start times (aware, IST) on ``date``.

    Raises ``ValidationFailed`` for a gap outside 5-240 minutes, a break with only one end or with
    its end not after its start, and slots that would run past midnight.
    """
    if not MIN_GAP <= gap_minutes <= MAX_GAP:
        raise ValidationFailed(
            f"The gap must be between {MIN_GAP} and {MAX_GAP} minutes.",
            field_errors={"gapMinutes": [f"Use {MIN_GAP} to {MAX_GAP} minutes."]},
        )
    if (break_start is None) != (break_end is None):
        raise ValidationFailed(
            "Give both the start and the end of the break, or neither.",
            field_errors={"breakStart": ["Give both ends of the break."]},
        )
    bs = be = None
    if break_start is not None and break_end is not None:
        bs, be = _minutes(break_start), _minutes(break_end)
        if be <= bs:
            raise ValidationFailed(
                "The break must end after it starts.",
                field_errors={"breakEnd": ["Enter a time after the break start."]},
            )
    starts: list[int] = []
    current = _minutes(first_slot)
    for _ in range(max(count, 0)):
        if bs is not None and be is not None and current < be and current + gap_minutes > bs:
            current = be  # starts inside the break or would run into it
        starts.append(current)
        current += gap_minutes
    if starts and starts[-1] + gap_minutes > 24 * 60:
        raise ValidationFailed(
            "These slots run past midnight. Start earlier or use a shorter gap.",
            field_errors={"firstSlot": ["Too many candidates for one day."]},
        )
    midnight = dt.datetime.combine(date, dt.time.min, tzinfo=IST)
    return [midnight + dt.timedelta(minutes=m) for m in starts]
