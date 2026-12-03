"""Shared helpers of the stages services."""

from __future__ import annotations

from apps.applications.models import Application
from apps.stages.selectors import CUSTOM_PREFIX


def tidy(value) -> str:
    return " ".join(str(value or "").split())


def occupied_by_open(company, *, job_ids=None) -> dict:
    """``{job_id: {custom stage key: open application count}}`` for open applications that sit in
    a custom stage (optionally only on ``job_ids``)."""
    qs = Application.objects.filter(company=company, is_open=True, stage__startswith=CUSTOM_PREFIX)
    if job_ids is not None:
        qs = qs.filter(job_post_id__in=job_ids)
    out: dict = {}
    for job_id, stage in qs.values_list("job_post_id", "stage"):
        bucket = out.setdefault(job_id, {})
        bucket[stage] = bucket.get(stage, 0) + 1
    return out
