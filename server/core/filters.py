"""List filter grammar (CONTRACTS sections 3 and 4.4).

``?search=`` · ``?<field>=a,b`` · ``?<field>_from=`` / ``_to=`` (ISO dates, IST calendar days on
datetime fields) · ``?<field>_min=`` / ``_max=`` · ``?<field>=true|false`` ·
``?sort=-field,field2``.
Unknown params are ignored; bad values raise ``ValidationFailed`` (400) with ``fieldErrors``.
"""

from __future__ import annotations

import datetime as dt
import decimal
import uuid
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from django.db import models
from django.db.models import Q, QuerySet
from django.http import QueryDict

from core.errors import ValidationFailed

IST = ZoneInfo("Asia/Kolkata")
MAX_SEARCH_LENGTH = 100
MAX_SEARCH_WORDS = 5
MAX_LIST_VALUES = 100


def _bad(param: str, message: str) -> ValidationFailed:
    return ValidationFailed(message, field_errors={param: [message]})


def resolve_field(model: type[models.Model], path: str) -> models.Field | None:
    """Follow ``a__b__c`` through relations to the final model field (None if not a field)."""
    current = model
    found = None
    for part in path.split("__"):
        if part in {"pk", "id"} and found is None:
            found = current._meta.pk
            continue
        try:
            found = current._meta.get_field(part)
        except Exception:  # noqa: BLE001
            return None
        if found.is_relation and getattr(found, "related_model", None):
            current = found.related_model
    return found if isinstance(found, models.Field) else None


@dataclass
class Filter:
    path: str

    def apply(self, qs: QuerySet, name: str, params: QueryDict) -> QuerySet:  # pragma: no cover
        raise NotImplementedError


def _split(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(",") if p.strip()][:MAX_LIST_VALUES]


@dataclass
class EnumFilter(Filter):
    choices: tuple[str, ...] | None = None  # when given, anything else is a 400

    def apply(self, qs, name, params):
        raw = params.get(name)
        if not raw:
            return qs
        values = _split(raw)
        if self.choices is not None:
            unknown = [v for v in values if v not in self.choices]
            if unknown:
                raise _bad(name, f"Choose from: {', '.join(self.choices)}.")
        return qs.filter(**{f"{self.path}__in": values}) if values else qs


@dataclass
class TextFilter(Filter):
    def apply(self, qs, name, params):
        raw = (params.get(name) or "").strip()
        return qs.filter(**{f"{self.path}__icontains": raw[:MAX_SEARCH_LENGTH]}) if raw else qs


@dataclass
class BoolFilter(Filter):
    def apply(self, qs, name, params):
        raw = params.get(name)
        if raw in (None, ""):
            return qs
        lowered = raw.strip().lower()
        if lowered not in {"true", "false"}:
            raise _bad(name, "Use true or false.")
        return qs.filter(**{self.path: lowered == "true"})


@dataclass
class RelationFilter(Filter):
    def apply(self, qs, name, params):
        raw = params.get(name)
        if not raw:
            return qs
        ids = []
        for part in _split(raw):
            try:
                ids.append(uuid.UUID(part))
            except ValueError:
                raise _bad(name, "Pick values from the list.") from None
        return qs.filter(**{f"{self.path}__in": ids}) if ids else qs


@dataclass
class NumberRangeFilter(Filter):
    def apply(self, qs, name, params):
        for suffix, lookup in (("_min", "gte"), ("_max", "lte")):
            raw = params.get(f"{name}{suffix}")
            if raw in (None, ""):
                continue
            try:
                value = decimal.Decimal(raw.strip())
                if not value.is_finite():
                    raise decimal.InvalidOperation
            except decimal.InvalidOperation:
                raise _bad(f"{name}{suffix}", "Enter a number.") from None
            qs = qs.filter(**{f"{self.path}__{lookup}": value})
        return qs


def _parse_date(param: str, raw: str) -> dt.date:
    try:
        return dt.date.fromisoformat(raw.strip())
    except ValueError:
        raise _bad(param, "Use the date format YYYY-MM-DD.") from None


@dataclass
class DateRangeFilter(Filter):
    def apply(self, qs, name, params):
        model_field = resolve_field(qs.model, self.path)
        is_datetime = isinstance(model_field, models.DateTimeField)
        raw_from, raw_to = params.get(f"{name}_from"), params.get(f"{name}_to")
        if raw_from:
            day = _parse_date(f"{name}_from", raw_from)
            if is_datetime:
                start = dt.datetime.combine(day, dt.time.min, tzinfo=IST)
                qs = qs.filter(**{f"{self.path}__gte": start})
            else:
                qs = qs.filter(**{f"{self.path}__gte": day})
        if raw_to:
            day = _parse_date(f"{name}_to", raw_to)
            if is_datetime:
                end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time.min, tzinfo=IST)
                qs = qs.filter(**{f"{self.path}__lt": end})
            else:
                qs = qs.filter(**{f"{self.path}__lte": day})
        return qs


@dataclass
class FilterSpec:
    fields: dict[str, Filter] = field(default_factory=dict)  # wire name -> filter
    search: list[str] = field(default_factory=list)  # ORM paths searched with icontains
    sort: dict[str, str] = field(default_factory=dict)  # wire name -> ORM path
    default_sort: str = "-created_at"


def _search_q(raw: str, paths: list[str]) -> Q | None:
    words = raw.strip()[:MAX_SEARCH_LENGTH].split()[:MAX_SEARCH_WORDS]
    if not words or not paths:
        return None
    combined = Q()
    for word in words:  # every word must match somewhere
        any_path = Q()
        for path in paths:
            any_path |= Q(**{f"{path}__icontains": word})
        combined &= any_path
    return combined


def _ordering(raw_sort: str | None, spec: FilterSpec) -> list[str]:
    wanted = [p.strip() for p in (raw_sort or "").split(",") if p.strip()]
    if not wanted:
        wanted = [p.strip() for p in spec.default_sort.split(",") if p.strip()]
        lenient = True
    else:
        lenient = False
    ordering: list[str] = []
    seen: set[str] = set()
    for item in wanted:
        descending = item.startswith("-")
        wire = item.lstrip("-")
        if wire in seen:
            continue
        seen.add(wire)
        path = spec.sort.get(wire)
        if path is None:
            if lenient:
                path = wire  # default sort may name an ORM path directly (e.g. created_at)
            else:
                allowed = ", ".join(sorted(spec.sort)) or "none"
                raise _bad("sort", f"Cannot sort by '{wire}'. You can sort by: {allowed}.")
        ordering.append(f"-{path}" if descending else path)
    return ordering


def apply_filters(qs: QuerySet, params: QueryDict, spec: FilterSpec) -> QuerySet:
    """Apply search, filters and ordering. Ordering is what ``paginate`` pages over."""
    search = params.get("search")
    if search:
        condition = _search_q(search, spec.search)
        if condition is not None:
            qs = qs.filter(condition)
    for name, flt in spec.fields.items():
        qs = flt.apply(qs, name, params)
    return qs.order_by(*_ordering(params.get("sort"), spec))
