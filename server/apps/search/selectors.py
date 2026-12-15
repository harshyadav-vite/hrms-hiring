"""Global search of the top bar (M01, U23).

What it searches, scoped to what the caller may see (never wider than the lists themselves):

* applications in ``readable_applications(ctx)`` (staff with ``applications.read``; on a panel job
  only applications with a live interview) by application-number prefix or candidate name;
* jobs in ``visible_jobs(ctx)`` by title.

It never searches by email or phone, and returns no contact details (names only): masking rules of
the grid are therefore not in play. The search text is used in the two queries only: it is not
logged, not put in an event and not echoed back.
"""

from __future__ import annotations

from apps.applications.selectors import Viewer, readable_applications
from apps.jobs.models import JobPost
from apps.jobs.scoping import job_permissions, panel_jobs, visible_jobs
from core.errors import ValidationFailed

MIN_LENGTH = 2
MAX_LENGTH = 100
LIMIT = 10


def clean_term(raw: str | None) -> str:
    term = " ".join((raw or "").split())
    if len(term) < MIN_LENGTH:
        raise ValidationFailed(
            "Type at least 2 characters to search.",
            field_errors={"search": ["Type at least 2 characters to search."]},
        )
    if len(term) > MAX_LENGTH:
        raise ValidationFailed(
            f"Use {MAX_LENGTH} characters or fewer.",
            field_errors={"search": [f"Use {MAX_LENGTH} characters or fewer."]},
        )
    return term


def _application_rows(ctx, term: str) -> list[dict]:
    from django.db.models import Q

    viewer = Viewer(ctx)
    found = (
        readable_applications(ctx)
        .filter(Q(number__istartswith=term) | Q(candidate__full_name__icontains=term))
        .select_related("job_post", "candidate")
        .order_by("-submitted_at", "number")[:LIMIT]
    )
    return [
        {
            "kind": "application",
            "id": str(a.pk),
            "title": a.candidate.full_name,
            "subtitle": f"{a.number} · {a.job_post.title} · {viewer.stage_label(a.stage)}",
            "to": f"/c/{ctx.company.slug}/applicants/{a.pk}",
        }
        for a in found
    ]


# Jobs people work on after publishing open the job page; the rest open the builder (U51).
LIVE_STATES = frozenset(
    {
        JobPost.STATE_PUBLISHED,
        JobPost.STATE_PAUSED,
        JobPost.STATE_CLOSED,
        JobPost.STATE_ARCHIVED,
    }
)


def _job_route(ctx, job: JobPost, *, on_panel: bool) -> str:
    """Where a job result leads. A live job opens its page for anyone with ``jobs.view`` on it or
    a real seat on its panel (``on_panel``); the builder needs ``jobs.view`` on the job and is where
    drafts, jobs in review and approved ones belong; anyone else goes to the applicants. A role
    that merely holds ``interviews.view`` never gets a link the page would refuse."""
    can_view = "jobs.view" in job_permissions(ctx, job)
    base = f"/c/{ctx.company.slug}"
    if job.state in LIVE_STATES and (can_view or on_panel):
        return f"{base}/jobs/{job.pk}"
    if can_view:
        return f"{base}/jobs/{job.pk}/build"
    return f"{base}/applicants"


def _job_rows(ctx, term: str) -> list[dict]:
    found = (
        visible_jobs(ctx)
        .filter(title__icontains=term)
        .select_related("department")
        .order_by("title")[:LIMIT]
    )
    on_panel = set(panel_jobs(ctx).values_list("pk", flat=True))
    rows = []
    for job in found:
        rows.append(
            {
                "kind": "job",
                "id": str(job.pk),
                "title": job.title,
                "subtitle": f"{job.department.name} · {job.get_state_display()}",
                "to": _job_route(ctx, job, on_panel=job.pk in on_panel),
            }
        )
    return rows


def search(ctx, raw_term: str | None) -> list[dict]:
    """Up to 10 applications then up to 10 jobs matching ``raw_term`` (at least 2 characters)."""
    term = clean_term(raw_term)
    return [*_application_rows(ctx, term), *_job_rows(ctx, term)]
