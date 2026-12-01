"""Read side of the public careers API and small shared helpers (CONTRACTS 6).

Everything that reaches a candidate or an anonymous visitor is built here by ``public_*_payload``
functions that list every field explicitly. Nothing is ever serialised from a model.
"""

from __future__ import annotations

from django.utils import timezone

from apps.jobs.models import JobPost

NOT_ACCEPTING_MESSAGE = "This job is not accepting applications."


def job_accepting(job: JobPost) -> bool:
    """A job takes applications only while it is published, active and before its closing time.
    Paused, closed, in re-review and archived posts do not (F07, CONTRACTS 12.9)."""
    if job.state != JobPost.STATE_PUBLISHED or job.status != "active":
        return False
    return job.closing_at is None or job.closing_at > timezone.now()


# States a visitor can reach by link: live, paused, closed, or sent back to review after having been
# published. Drafts, never-published posts and archived posts do not exist for the public (404).
REACHABLE_STATES = ("published", "paused", "closed", "in_review", "approved")


def reachable_jobs():
    """Job posts a visitor may open by link (any visibility: link_only and internal too)."""
    from django.db.models import Q

    return JobPost.objects.select_related("company", "department", "employment_type").filter(
        Q(state__in=("published", "paused", "closed"))
        | Q(state__in=("in_review", "approved"), published_at__isnull=False),
        status="active",
        company__status="active",
    )


def reachable_job_by_id(job_id) -> JobPost | None:
    return reachable_jobs().filter(pk=job_id).first()
