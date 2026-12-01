"""Server-side formats (CONTRACTS section 4.19, D01 to D04). Always IST, always these helpers."""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def to_ist(value: dt.datetime) -> dt.datetime:
    """Aware datetimes convert to IST; a naive one is taken to be UTC (what the database stores)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    return value.astimezone(IST)


def _as_date(value: dt.date | dt.datetime) -> dt.date:
    if isinstance(value, dt.datetime):
        return to_ist(value).date()
    return value


def fmt_date(d: dt.date | dt.datetime) -> str:
    """``30-11-2026``"""
    return _as_date(d).strftime("%d-%m-%Y")


def fmt_date_long(d: dt.date | dt.datetime) -> str:
    """``30 Nov 2026`` (letters and emails)."""
    day = _as_date(d)
    return f"{day.day:02d} {day.strftime('%b %Y')}"


def fmt_time(t_or_dt: dt.time | dt.datetime) -> str:
    """``02:30 PM`` (12-hour everywhere)."""
    value = to_ist(t_or_dt).time() if isinstance(t_or_dt, dt.datetime) else t_or_dt
    return value.strftime("%I:%M %p")


def fmt_datetime(d: dt.datetime) -> str:
    """``30-11-2026 02:30 PM``"""
    local = to_ist(d)
    return f"{fmt_date(local)} {fmt_time(local)}"


def _group_indian(digits: str) -> str:
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join([*parts, tail])


def fmt_inr(amount: int | Decimal) -> str:
    """``₹ 6,00,000``; paise are shown only when non-zero (``₹ 1,234.50``)."""
    value = Decimal(amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if value < 0 else ""
    whole, _, frac = f"{abs(value):.2f}".partition(".")
    text = _group_indian(whole)
    if frac != "00":
        text = f"{text}.{frac}"
    return f"{sign}₹ {text}"


def fmt_experience(years: int, months: int) -> str:
    """``3 yrs 4 mos`` (D09: years plus months)."""
    return f"{years} yrs {months} mos"


def fmt_score(x: int | float | Decimal | str) -> str:
    """One decimal place (H10): ``7.5``, ``7`` becomes ``7.0``."""
    return str(Decimal(str(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
