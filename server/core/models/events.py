"""The append-only event log (CONTRACTS section 4.8).

The table is created by a RunSQL migration as a range-partitioned table (monthly partitions plus a
DEFAULT partition) with a trigger that raises on UPDATE and DELETE (A02). Django only maps it
(``managed = False``). The real primary key is (``id``, ``occurred_at``); the model declares ``id``
as its primary key, which is enough because ids are unique UUIDv7 values.
"""

from __future__ import annotations

from django.db import models
from django.utils import timezone

from core.ids import uuid7


class Event(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    occurred_at = models.DateTimeField(default=timezone.now)
    company = models.ForeignKey(
        "companies.Company",
        null=True,
        blank=True,
        on_delete=models.DO_NOTHING,
        related_name="+",
        db_constraint=False,
    )
    actor = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.DO_NOTHING,
        related_name="+",
        db_constraint=False,
    )
    actor_label = models.CharField(max_length=200, blank=True, default="")
    event_type = models.CharField(max_length=120)
    subject_type = models.CharField(max_length=60, blank=True, default="")
    subject_id = models.UUIDField(null=True, blank=True)
    payload = models.JSONField(default=dict)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True, default="")
    request_id = models.CharField(max_length=64, blank=True, default="")
    session_id = models.UUIDField(null=True, blank=True)
    source = models.CharField(max_length=20, blank=True, default="api")
    is_privileged = models.BooleanField(default=False)

    class Meta:
        managed = False
        db_table = "core_event"
