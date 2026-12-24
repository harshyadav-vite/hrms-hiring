"""Row-level scoping of job posts (CONTRACTS 5.3, plan "Users and roles", E05-E08).

Every selector for job data starts from ``visible_jobs(ctx)`` (or ``get_job_for``). A job of
another company is always ``NOT_FOUND``, never ``FORBIDDEN``.

Who sees which jobs (the union of everything that applies, E07):

* technical admin, HR admin, recruiter: every job of the company (E06);
* hiring manager: jobs of their departments (``ctx.department_ids``, E05) and jobs where they are
  the named hiring manager;
* anybody: jobs whose panel includes them (E08).

Keys are resolved per job (``job_permissions``): role keys on jobs in the user's staff scope,
panel keys (``registry.PANEL_KEYS`` + interviews.view / masters.view) on jobs they sit on the
panel of (AS-08), the union where both apply.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db.models import Q, QuerySet

from apps.jobs.models import JobPost
from core.errors import Forbidden, NotFound
from core.permissions import registry

# Roles that see every job of the company (E06). Technical admins are included.
ALL_JOBS_ROLES = frozenset({"technical_admin", "hr_admin", "recruiter"})

# What a panel member holds on a job they sit on, besides the registry's PANEL_KEYS: the two keys
# of the ``panel_member`` role ("my interviews", masters lookups). Nothing else (AS-08).
PANEL_BASE_KEYS = frozenset({"interviews.view", "masters.view"})


def panel_job_keys() -> frozenset[str]:
    """Every key a panel member holds on the jobs they sit on (and nothing more there)."""
    return registry.PANEL_KEYS | PANEL_BASE_KEYS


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


def in_staff_scope(ctx, job: JobPost) -> bool:
    """Is ``job`` one of the jobs the user's *roles* give them (``staff_jobs``)?"""
    if job.company_id != ctx.company.pk:
        return False
    if ctx.roles & ALL_JOBS_ROLES:
        return True
    if "hiring_manager" in ctx.roles:
        return job.department_id in ctx.department_ids or (
            ctx.user is not None and job.hiring_manager_id == ctx.user.pk
        )
    return False


def job_permissions(ctx, job: JobPost) -> frozenset[str]:
    """The keys the user holds **on this job**.

    * a job in the user's staff scope: all their role keys (``ctx.perms``);
    * a job they sit on the panel of: the panel keys (``panel_job_keys``);
    * both: the union; neither: nothing.

    A role key never leaks onto a job the user sees only as a panel member: a hiring manager
    on the panel of another department's job holds panel keys there, not ``applications.read``,
    ``jobs.create``, ``offers.release`` or ``documents.request``.
    """
    keys: frozenset[str] = frozenset()
    if in_staff_scope(ctx, job):
        keys |= ctx.perms
    if (
        job.company_id == ctx.company.pk
        and ctx.user is not None
        and job.panel.filter(pk=ctx.user.pk).exists()
    ):
        keys |= panel_job_keys()
    return keys


def job_permissions_for(ctx, jobs) -> dict:
    """``{job pk: keys held on that job}`` for already loaded jobs, in one query (a list page).

    Same rules as ``job_permissions`` (role keys inside the staff scope, panel keys on a panel
    seat, the union of both); jobs of another company get nothing.
    """
    jobs = list(jobs)
    seats: set = set()
    if ctx.user is not None and jobs:
        through = JobPost.panel.through
        seats = set(
            through.objects.filter(
                user_id=ctx.user.pk, jobpost_id__in=[j.pk for j in jobs]
            ).values_list("jobpost_id", flat=True)
        )
    out: dict = {}
    for job in jobs:
        keys: frozenset[str] = frozenset()
        if in_staff_scope(ctx, job):
            keys |= ctx.perms
        if job.company_id == ctx.company.pk and job.pk in seats:
            keys |= panel_job_keys()
        out[job.pk] = keys
    return out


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
