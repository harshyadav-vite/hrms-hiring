from __future__ import annotations

from django.conf import settings
from django.db import models

from core.base_models import BaseModel


class JobRun(BaseModel):
    """One run of a scheduled or tracked job (``@tracked_job``)."""

    STATE_RUNNING = "running"
    STATE_OK = "ok"
    STATE_FAILED = "failed"

    name = models.CharField(max_length=120, db_index=True)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    state = models.CharField(
        max_length=10,
        choices=[(STATE_RUNNING, "Running"), (STATE_OK, "OK"), (STATE_FAILED, "Failed")],
        default=STATE_RUNNING,
    )
    counts = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )

    class Meta:
        indexes = [models.Index(fields=["name", "-started_at"], name="jobrun_name_started")]


class FailedJob(BaseModel):
    """A task that failed after its retries. ``args`` is redacted before it is stored."""

    task_name = models.CharField(max_length=200, db_index=True)
    task_id = models.CharField(max_length=80, blank=True, default="")
    args = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    failed_at = models.DateTimeField()
    retried_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
