"""Gap-free numbers (CONTRACTS section 4.14, D06 to D08). All dates are IST (AS-29).

``next_value`` takes a row lock on ``core_sequence(kind, scope)``, so two transactions never get
the same number and a rolled-back transaction gives its number back. It must run in ``atomic()``.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.db import connection
from django.db.models import F
from django.utils import timezone

from core.models import Sequence

IST = ZoneInfo("Asia/Kolkata")


def ist_today() -> dt.date:
    return timezone.now().astimezone(IST).date()


def financial_year(d: dt.date) -> str:
    """April to March: 2026-11-30 -> ``2026-27``; 2027-03-31 -> ``2026-27``."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def next_value(kind: str, scope: str) -> int:
    if not connection.in_atomic_block:
        raise RuntimeError("next_value() must be called inside transaction.atomic()")
    Sequence.objects.bulk_create([Sequence(kind=kind, scope=scope, value=0)], ignore_conflicts=True)
    row = Sequence.objects.select_for_update().get(kind=kind, scope=scope)
    Sequence.objects.filter(pk=row.pk).update(value=F("value") + 1)
    return row.value + 1


def _pad(n: int) -> str:
    return f"{n:04d}"  # grows naturally past 9999


def application_number(*, company_code: str, dept_code: str, on: dt.date) -> str:
    """``VDTC-AUD-2026-0042`` (D06): sequence per company + department + calendar year."""
    company, dept = company_code.upper(), dept_code.upper()
    n = next_value("application", f"{company}:{dept}:{on.year}")
    return f"{company}-{dept}-{on.year}-{_pad(n)}"


def requisition_number(*, company_code: str, on: dt.date) -> str:
    """``REQ-VDTC-2026-0007`` (D07): sequence per company + calendar year."""
    company = company_code.upper()
    n = next_value("requisition", f"{company}:{on.year}")
    return f"REQ-{company}-{on.year}-{_pad(n)}"


def offer_reference(*, company_code: str, on: dt.date) -> str:
    """``VDTC/HR/OL/2026-27/0003`` (D08): sequence per company + financial year."""
    company = company_code.upper()
    fy = financial_year(on)
    n = next_value("offer", f"{company}:{fy}")
    return f"{company}/HR/OL/{fy}/{_pad(n)}"
