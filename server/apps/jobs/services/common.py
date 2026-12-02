"""Shared helpers of the jobs services: loading a job for an edit under a row lock."""

from __future__ import annotations

from django.db import connection

from apps.jobs.models import JobPost
from apps.jobs.scoping import get_job_for
from core.base_models import check_unchanged
from core.errors import StateNotAllowed

STATE_BLOCK = {
    "in_review": "This post is in review. It can be edited again once it is sent back.",
    "closed": "This post is closed. Reopen it, or clone it to start a new one.",
    "archived": "This post is archived.",
}
EDITABLE_STATES = ("draft", "approved", "published", "paused")


def require_atomic() -> None:
    if not connection.in_atomic_block:
        raise RuntimeError("This must run inside transaction.atomic() (it relies on row locks).")


def lock_job_for_edit(
    ctx, job_id, *, need: str = "jobs.create", expected_updated_at=None
) -> JobPost:
    """The job, locked, if the user holds ``need`` on it and its state allows edits.

    Errors: ``NOT_FOUND`` (outside the user's scope or another company), ``FORBIDDEN`` (visible but
    no key, e.g. a panel-only user), ``STATE_NOT_ALLOWED`` (in review, closed, archived),
    ``STALE_WRITE``. Call inside ``transaction.atomic()``.
    """
    require_atomic()
    job = get_job_for(ctx, job_id, need=need)  # scope and key, before anything is locked
    job = JobPost.objects.select_for_update().get(pk=job.pk)
    if job.state not in EDITABLE_STATES:
        raise StateNotAllowed(STATE_BLOCK[job.state])
    check_unchanged(job, expected_updated_at)
    return job
