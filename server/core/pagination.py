"""Cursor pagination over (sort keys..., pk) (CONTRACTS sections 3 and 4.4).

``paginate`` pages over the ordering already set on the queryset (``apply_filters`` sets it from
``?sort=``) plus ``pk`` as a tiebreaker, so rows with equal sort keys are neither skipped nor
repeated between pages. NULLs sort as the largest value (PostgreSQL default: last ascending, first
descending) and the cursor logic follows the same rule.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from typing import Any

from django.db import models
from django.db.models import F, Q, QuerySet
from django.http import QueryDict

from core.errors import ValidationFailed
from core.filters import resolve_field

PAGE_SIZES = (25, 50, 100, 250)
DEFAULT_PAGE_SIZE = 50


def page_size_from(params: QueryDict) -> int:
    raw = params.get("pageSize") or params.get("page_size")
    if not raw:
        return DEFAULT_PAGE_SIZE
    try:
        size = int(raw)
    except ValueError:
        size = -1
    if size not in PAGE_SIZES:
        raise ValidationFailed(
            f"Page size must be one of {', '.join(map(str, PAGE_SIZES))}.",
            field_errors={"pageSize": [f"Use one of {', '.join(map(str, PAGE_SIZES))}."]},
        )
    return size


def _encode(direction: str, values: list[Any]) -> str:
    raw = json.dumps({"d": direction, "v": values}, default=str, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode(cursor: str) -> tuple[str, list[Any]]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        direction, values = data["d"], data["v"]
        if direction not in {"n", "p"} or not isinstance(values, list):
            raise ValueError
        return direction, values
    except Exception:  # noqa: BLE001
        raise ValidationFailed(
            "That page link is no longer valid. Reload the list.",
            field_errors={"cursor": ["Invalid cursor."]},
        ) from None


def _keys(qs: QuerySet) -> list[tuple[str, bool]]:
    """(orm path, descending) for each ordering term, then pk."""
    keys: list[tuple[str, bool]] = []
    for term in qs.query.order_by:
        if not isinstance(term, str):
            raise TypeError("paginate() needs plain field names in order_by()")
        if term in {"pk", "-pk"}:
            continue
        keys.append((term.lstrip("-"), term.startswith("-")))
    keys.append(("pk", False))
    return keys


def _coerce(model: type[models.Model], path: str, value: Any) -> Any:
    if value is None:
        return None
    model_field = resolve_field(model, path)
    if model_field is None:
        return value
    try:
        return model_field.to_python(value)
    except Exception:  # noqa: BLE001
        raise ValidationFailed(
            "That page link is no longer valid. Reload the list.",
            field_errors={"cursor": ["Invalid cursor."]},
        ) from None


def _after(path: str, descending: bool, value: Any) -> Q:
    """Rows that sort strictly after ``value`` on this key (NULL = largest)."""
    if not descending:
        if value is None:
            return Q(pk__in=[])  # nothing sorts after NULL ascending
        return Q(**{f"{path}__gt": value}) | Q(**{f"{path}__isnull": True})
    if value is None:
        return Q(**{f"{path}__isnull": False})
    return Q(**{f"{path}__lt": value})


def _equal(path: str, value: Any) -> Q:
    return Q(**{f"{path}__isnull": True}) if value is None else Q(**{path: value})


def _cursor_filter(keys, values, *, forward: bool) -> Q:
    result = Q(pk__in=[])
    prefix = Q()
    for index, (path, descending) in enumerate(keys):
        # Going backwards is going forwards with every direction flipped.
        flipped = descending if forward else not descending
        step = prefix & _after(path, flipped, values[index])
        result = step if index == 0 else (result | step)
        prefix = prefix & _equal(path, values[index])
    return result


def _row_values(row: models.Model, count: int) -> list[Any]:
    return [getattr(row, f"_pg{i}") for i in range(count)]


def paginate(
    qs: QuerySet, params: QueryDict, *, to_payload: Callable[[models.Model], dict]
) -> dict:
    size = page_size_from(params)
    keys = _keys(qs)
    total = qs.order_by().count()

    annotations = {f"_pg{i}": F(path) for i, (path, _) in enumerate(keys)}
    forward_order = [(f"-_pg{i}" if desc else f"_pg{i}") for i, (_, desc) in enumerate(keys)]
    ordered = qs.annotate(**annotations).order_by(*forward_order)  # includes the pk tiebreaker

    direction, cursor_values = "n", None
    raw_cursor = params.get("cursor")
    if raw_cursor:
        direction, cursor_values = _decode(raw_cursor)
        if len(cursor_values) != len(keys):
            raise ValidationFailed(
                "That page link is no longer valid. Reload the list.",
                field_errors={"cursor": ["Invalid cursor."]},
            )
        cursor_values = [
            _coerce(qs.model, path, value)
            for (path, _), value in zip(keys, cursor_values, strict=True)
        ]

    if direction == "n":
        page_qs = ordered
        if cursor_values is not None:
            page_qs = page_qs.filter(_cursor_filter(keys, cursor_values, forward=True))
        rows = list(page_qs[: size + 1])
        has_more = len(rows) > size
        rows = rows[:size]
        has_prev = cursor_values is not None and bool(rows)
        has_next = has_more
    else:
        reverse_order = [
            (f"_pg{i}" if descending else f"-_pg{i}") for i, (_, descending) in enumerate(keys)
        ]
        page_qs = ordered.order_by(*reverse_order).filter(
            _cursor_filter(keys, cursor_values, forward=False)
        )
        rows = list(page_qs[: size + 1])
        has_prev = len(rows) > size
        rows = rows[:size][::-1]
        has_next = bool(rows)

    count = len(keys)
    next_cursor = _encode("n", _row_values(rows[-1], count)) if rows and has_next else None
    prev_cursor = _encode("p", _row_values(rows[0], count)) if rows and has_prev else None
    return {
        "results": [to_payload(row) for row in rows],
        "nextCursor": next_cursor,
        "prevCursor": prev_cursor,
        "count": total,
    }
