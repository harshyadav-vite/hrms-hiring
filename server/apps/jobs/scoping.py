"""Row-level scoping of job posts (CONTRACTS 5.3, plan "Users and roles", E05-E08).

Every selector for job data starts from ``visible_jobs(ctx)`` (or ``get_job_for``). A job of
another company is always ``NOT_FOUND``, never ``FORBIDDEN``.

Who sees which jobs (the union of everything that applies, E07):

* technical admin, HR admin, recruiter: every job of the company (E06);
* hiring manager: jobs of their departments (``ctx.department_ids``, E05) and jobs where they are
  the named hiring manager;
* anybody: jobs whose panel includes them (E08).

Panel keys are held per job by that job's panel members only (AS-08): ``job_permissions`` adds
them on top of ``ctx.perms`` for a job the user sits on.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db.models import Q, QuerySet

from apps.jobs.models import JobPost
from core.errors import Forbidden, NotFound
from core.permissions import registry

# Roles that see every job of the company (E06). Technical admins are included.
ALL_JOBS_ROLES = frozenset({"technical_admin", "hr_admin", "recruiter"})

# CONTRACTS 4.6 gives these keys to the HR admin, recruiter and hiring manager *and* to a job's
# panel. The registry refuses a key that is in both a role bundle and PANEL_GRANTS, so they are
# listed here and added by ``job_permissions`` together with the registry's PANEL_KEYS.
PANEL_SHARED_KEYS = frozenset(
    {
        "documents.view",
        "assessments.view",
        "applications.notes",
        "applications.print",
        "interviews.packet.view",
    }
)


def panel_keys() -> frozenset[str]:
    """Every key a panel member holds on the jobs they sit on."""
    return registry.PANEL_KEYS | PANEL_SHARED_KEYS


def _company_jobs(ctx) -> QuerySet[JobPost]:
    return JobPost.objects.filter(company_id=ctx.company.pk)


def panel_jobs(ctx) -> QuerySet[JobPost]:
    """Jobs of the company whose panel includes the user."""
    if ctx.user is None:
        return JobPost.objects.none()
    through = JobPost.panel.through
    ids = through.objects.filter(user_id=ctx.user.pk).values("jobpost_id")
    return _company_jobs(ctx).filter(pk__in=ids)


def staff_jobs(ctx) -> QuerySet[JobPost]:
    """Jobs visible through the user's roles alone (not through the panel)."""
    if ctx.roles & ALL_JOBS_ROLES:
        return _company_jobs(ctx)
    if "hiring_manager" in ctx.roles:
        scope = Q(department_id__in=ctx.department_ids)
        if ctx.user is not None:
            scope |= Q(hiring_manager_id=ctx.user.pk)
        return _company_jobs(ctx).filter(scope)
    return JobPost.objects.none()


def visible_jobs(ctx) -> QuerySet[JobPost]:
    """Job posts the user may see in the session company: role scope union panel jobs."""
    base = _company_jobs(ctx)
    if ctx.roles & ALL_JOBS_ROLES:
        return base
    scope = Q(pk__in=staff_jobs(ctx).values("pk")) | Q(pk__in=panel_jobs(ctx).values("pk"))
    return base.filter(scope)


def job_permissions(ctx, job: JobPost) -> frozenset[str]:
    """``ctx.perms`` plus the panel keys when the user is on this job's panel."""
    if ctx.user is not None and job.panel.filter(pk=ctx.user.pk).exists():
        return ctx.perms | panel_keys()
    return ctx.perms


def get_job_for(ctx, job_id, *, need: str) -> JobPost:
    """The job, if the user may see it and holds ``need`` on it.

    A job that does not exist, belongs to another company or is outside the user's scope is
    ``NOT_FOUND``; a visible job on which the user lacks ``need`` is ``FORBIDDEN``.
    """
    try:
        job = visible_jobs(ctx).filter(pk=job_id).first()
    except (ValueError, TypeError, ValidationError):  # malformed id
        job = None
    if job is None:
        raise NotFound("We could not find that job.")
    if need not in job_permissions(ctx, job):
        raise Forbidden("You do not have permission to do that on this job.")
    return job
