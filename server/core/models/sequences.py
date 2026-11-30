from __future__ import annotations

from django.db import models


class Sequence(models.Model):
    """Gap-free counters per (kind, scope), advanced under a row lock (``core.sequences``)."""

    kind = models.CharField(max_length=40)
    scope = models.CharField(max_length=120)
    value = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["kind", "scope"], name="sequence_unique_kind_scope"),
            models.CheckConstraint(condition=models.Q(value__gte=0), name="sequence_value_nonneg"),
        ]
