from __future__ import annotations

from django.db import models


class RateCounter(models.Model):
    """Fixed-window counter. ``bucket`` = "<key>|<window start epoch>"; rows expire, then purge."""

    bucket = models.CharField(max_length=250, primary_key=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)
