"""Auto-close at 23:59 IST on the closing date (F07, plan Tab 1). Run every five minutes by beat."""

from __future__ import annotations

import structlog
from django.utils import timezone

from apps.jobs.kernel import transition_job
from apps.jobs.models import JobPost
from apps.jobs.services.review_actions import AUTO_CLOSE_COMMENT
from core.errors import DomainError
from core.tenancy import system_context

log = structlog.get_logger("hrms.jobs")


def auto_close_due_jobs(now=None) -> dict:
    """Close every published or paused post whose ``closing_at`` has passed. Idempotent: a closed
    post is no longer selected, and a post another process closed first is skipped. One bad post
    never stops the rest. Returns the counts recorded in the JobRun."""
    now = now or timezone.now()
    due = list(
        JobPost.objects.filter(state__in=("published", "paused"), closing_at__lte=now)
        .select_related("company")
        .order_by("closing_at", "id")
    )
    closed = skipped = failed = 0
    for job in due:
        ctx = system_context(job.company, "celery")
        try:
            transition_job(job_id=job.pk, to_state="closed", ctx=ctx, comment=AUTO_CLOSE_COMMENT)
            closed += 1
        except DomainError as exc:  # closed or archived by someone else meanwhile
            skipped += 1
            log.info("jobs.auto_close.skipped", job_id=str(job.pk), code=exc.code)
        except Exception:  # noqa: BLE001 - keep going; the JobRun shows the failure count
            failed += 1
            log.error("jobs.auto_close.failed", job_id=str(job.pk), exc_info=True)
    return {"due": len(due), "closed": closed, "skipped": skipped, "failed": failed}
