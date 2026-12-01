"""Abstract base models and diff helpers (CONTRACTS section 4.2)."""

from __future__ import annotations

import datetime as dt
import decimal
import uuid
from collections.abc import Iterable
from typing import Any

from django.conf import settings
from django.db import models
from django.utils.dateparse import parse_datetime

from core.errors import StaleWrite
from core.ids import uuid7


class BaseModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    # null = system or candidate
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )

    class Meta:
        abstract = True


class ActivationMixin(models.Model):
    """Soft delete only: records are deactivated, never deleted."""

    STATUS_ACTIVE = "active"
    STATUS_INACTIVE = "inactive"
    STATUS_CHOICES = [(STATUS_ACTIVE, "Active"), (STATUS_INACTIVE, "Inactive")]

    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default=STATUS_ACTIVE, db_index=True
    )
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )
    deactivation_reason = models.TextField(blank=True, default="")

    class Meta:
        abstract = True


class CompanyOwned(models.Model):
    company = models.ForeignKey(
        "companies.Company", on_delete=models.RESTRICT, related_name="+", db_index=True
    )

    class Meta:
        abstract = True


# --- snapshots and diffs ---


def json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dt.datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return "[binary]"
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [json_safe(v) for v in value]
        return sorted(items, key=str) if isinstance(value, (set, frozenset)) else items
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    return str(value)


def snapshot(instance: models.Model, fields: Iterable[str]) -> dict:
    """JSON-safe copy of selected fields: foreign keys by id, many-to-many as a sorted id list."""
    out: dict[str, Any] = {}
    for name in fields:
        try:
            field = instance._meta.get_field(name)
        except Exception:  # noqa: BLE001 - properties and annotations
            out[name] = json_safe(getattr(instance, name, None))
            continue
        if field.many_to_many:
            out[name] = (
                sorted(str(pk) for pk in getattr(instance, name).values_list("pk", flat=True))
                if instance.pk
                else []
            )
        elif field.is_relation and field.many_to_one:
            out[name] = json_safe(getattr(instance, field.attname))
        else:
            out[name] = json_safe(getattr(instance, name))
    return out


def diff_changed(before: dict, after: dict) -> dict:
    """``{"before": {changed keys}, "after": {changed keys}}`` for the event payload."""
    changed_before: dict[str, Any] = {}
    changed_after: dict[str, Any] = {}
    for key in {*before, *after}:
        old, new = before.get(key), after.get(key)
        if old != new:
            changed_before[key] = old
            changed_after[key] = new
    return {"before": changed_before, "after": changed_after}


def check_unchanged(instance: models.Model, expected_updated_at: Any) -> None:
    """Optimistic concurrency: raise ``StaleWrite`` if the row changed since the client read it.

    ``expected_updated_at`` is the ``updatedAt`` the client last saw (ISO string or datetime).
    ``None`` skips the check, for callers that did not send it.
    """
    if expected_updated_at is None:
        return
    expected = expected_updated_at
    if isinstance(expected, str):
        expected = parse_datetime(expected)

    # JSON encoders trim timestamps to milliseconds, so compare at that precision.
    def _ms(value):
        return value.replace(microsecond=value.microsecond // 1000 * 1000)

    if expected is None or instance.updated_at is None or _ms(expected) != _ms(instance.updated_at):
        raise StaleWrite(
            "This record was changed by someone else while you were editing. "
            "Refresh to see the latest version, then try again."
        )
