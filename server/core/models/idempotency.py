from __future__ import annotations

from django.db import models
from django.utils import timezone


class IdempotencyRecord(models.Model):
    STATE_IN_PROGRESS = "in_progress"
    STATE_DONE = "done"

    key = models.CharField(max_length=80)
    scope = models.CharField(max_length=120)  # user id, or "public:<ip>"
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=300)
    request_hash = models.CharField(max_length=64)
    state = models.CharField(
        max_length=12,
        choices=[(STATE_IN_PROGRESS, "In progress"), (STATE_DONE, "Done")],
        default=STATE_IN_PROGRESS,
    )
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.TextField(null=True, blank=True)  # exact bytes of the first response
    content_type = models.CharField(max_length=100, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["scope", "key"], name="idempotency_unique_scope_key"),
        ]
