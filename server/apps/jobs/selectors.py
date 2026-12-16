"""Reads for job posts: list rows, the detail payload every builder tab reads, the eligible
requisitions and the people pickers. Every query starts from ``apps.jobs.scoping`` or from the
session company (CONTRACTS 5.3); payloads are hand-built dicts in wire shape (snake_case here,
camelCase on the wire)."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, IntegerField, OuterRef, QuerySet, Subquery, Sum
from django.db.models.functions import Coalesce

from apps.accounts.models import CompanyMembership
from apps.applications.models import Application
from apps.jobs.kernel import LIVE_STATES, approval_blocked_reason, job_readiness_missing
from apps.jobs.models import JOB_STATES, JobPost, JobReview
from apps.jobs.scoping import job_permissions, staff_jobs, visible_jobs
from apps.requisitions.models import Requisition
from apps.stages.selectors import company_templates
from core.errors import Forbidden, NotFound
from core.filters import (
    DateRangeFilter,
    EnumFilter,
    FilterSpec,
    NumberRangeFilter,
    RelationFilter,
)
from core.html_sanitizer import is_blank_html, sanitize_job_text

IST = ZoneInfo("Asia/Kolkata")

EDITABLE_STATES = ("draft", "approved", "published", "paused")

# Edits to these on a live post send it back to review (plan "Review and publishing", brief).
# Tabs 3-6 and the other tab-1 fields are logged but do not (AS-127).
RE_REVIEW_FIELDS = (
    "title",
    "description",
    "responsibilities",
    "requirements",
    "salary_min",
    "salary_max",
    "show_salary",
)

# state -> actions that make sense in it; each needs the key below on this job
ACTIONS_BY_STATE: dict[str, tuple[str, ...]] = {
    "draft": ("submit_review", "archive"),
    "in_review": ("approve", "send_back"),
    "approved": ("publish",),
    "published": ("pause", "close"),
    "paused": ("resume", "close"),
    "closed": ("reopen", "archive"),
    "archived": (),
}
ACTION_KEY = {
    "submit_review": "jobs.submit_review",
    "approve": "jobs.approve",
    "send_back": "jobs.approve",
    "publish": "jobs.publish",
    "pause": "jobs.publish",
    "resume": "jobs.publish",
    "close": "jobs.publish",
    "reopen": "jobs.publish",
    "archive": "jobs.publish",
    "clone": "jobs.create",
}


# --- dates and links ---


def closing_date_of(job: JobPost) -> dt.date | None:
    return job.closing_at.astimezone(IST).date() if job.closing_at else None


def closing_at_for(day: dt.date) -> dt.datetime:
    """A closing date means 23:59 IST on that day (F07, plan Tab 1)."""
    return dt.datetime.combine(day, dt.time(23, 59), tzinfo=IST)


def public_url(job: JobPost) -> str:
    return f"{settings.PUBLIC_URL.rstrip('/')}/careers/{job.company.slug}/jobs/{job.slug}"


# --- requisition scope and F03 ---


def requisition_visible(ctx, requisition: Requisition) -> bool:
    """HR admin, recruiter and technical admin see every requisition of the company; a hiring
    manager their departments' and the ones they raised (CONTRACTS 4.6 matrix)."""
    if requisition.company_id != ctx.company.pk:
        return False
    if ctx.roles & {"technical_admin", "hr_admin", "recruiter"}:
        return True
    if "hiring_manager" in ctx.roles:
        return requisition.department_id in ctx.department_ids or (
            ctx.user is not None and requisition.raised_by_id == ctx.user.pk
        )
    return False


def used_openings(requisition: Requisition, *, exclude_job_id=None) -> int:
    """Openings already given to the non-archived job posts of a requisition (F03)."""
    qs = JobPost.objects.filter(requisition=requisition).exclude(state="archived")
    if exclude_job_id is not None:
        qs = qs.exclude(pk=exclude_job_id)
    return qs.aggregate(total=Sum("openings"))["total"] or 0


def eligible_requisitions(ctx) -> list[dict]:
    """Approved requisitions of the company the user may open a job post for, with the openings
    still free. Newest first."""
    used = (
        JobPost.objects.filter(requisition=OuterRef("pk"))
        .exclude(state="archived")
        .order_by()
        .values("requisition")
        .annotate(total=Sum("openings"))
        .values("total")
    )
    qs = (
        Requisition.objects.filter(company=ctx.company, state="approved")
        .select_related("department")
        .annotate(used=Coalesce(Subquery(used, output_field=IntegerField()), 0))
        .order_by("-created_at")
    )
    rows = []
    for req in qs[:500]:
        if not requisition_visible(ctx, req):
            continue
        remaining = req.openings - req.used
        if remaining <= 0:
            continue
        rows.append(
            {
                "id": str(req.pk),
                "number": req.number,
                "role_title": req.role_title,
                "department_name": req.department.name,
                "openings": req.openings,
                "remaining": remaining,
                "reason": req.reason,  # the dialog shows the rehire defaults note (U57)
            }
        )
    return rows


def rehire_defaults_payload(ctx, row=None) -> dict:
    """The Rehire defaults settings page: the three values, the companies' own templates to pick
    from (names only) and a note that no test set is added. Every query is company-scoped."""
    from apps.jobs.services.rehire_defaults import form_template_model, get_rehire_defaults

    row = row or get_rehire_defaults(ctx.company, actor=ctx.actor)
    stage_templates = list(
        company_templates(ctx.company).order_by("name").values("pk", "name")[:200]
    )
    form_templates = list(
        form_template_model()
        .objects.filter(company=ctx.company, kind="application")
        .order_by("name")
        .values("pk", "name")[:200]
    )

    def ref(obj):
        return {"id": str(obj.pk), "name": obj.name} if obj is not None else None

    return {
        "stage_template": ref(row.stage_template),
        "form_template": ref(row.form_template),
        "visibility": row.visibility,
        "updated_at": row.updated_at,
        "options": {
            "stage_templates": [{"id": str(t["pk"]), "name": t["name"]} for t in stage_templates],
            "form_templates": [{"id": str(t["pk"]), "name": t["name"]} for t in form_templates],
        },
        "no_test_set": True,
    }


def company_people(ctx) -> list[dict]:
    """Active members of the company for the panel, hiring manager and recruiter pickers."""
    members = (
        CompanyMembership.objects.filter(
            company=ctx.company, status="active", user__status="active"
        )
        .select_related("user")
        .order_by("user__full_name")
    )
    return [
        {"id": str(m.user_id), "full_name": m.user.full_name, "email": m.user.email}
        for m in members
    ]


# --- list ---


def list_filter_spec() -> FilterSpec:
    return FilterSpec(
        fields={
            "state": EnumFilter("state", choices=tuple(JOB_STATES)),
            "department": RelationFilter("department_id"),
            "location": RelationFilter("locations"),
            "closing": DateRangeFilter("closing_at"),
            "openings": NumberRangeFilter("openings"),
        },
        search=["title", "slug", "department__name"],
        sort={
            "title": "title",
            "state": "state",
            "department": "department__name",
            "openings": "openings",
            "hiredCount": "hired_count",
            "closingAt": "closing_at",
            "closing": "closing_at",
            "applicationsCount": "applications_count",
            "updatedAt": "updated_at",
            "createdAt": "created_at",
        },
        default_sort="-updated_at",
    )


def listed_jobs(ctx) -> QuerySet[JobPost]:
    """The grid: jobs in the user's *role* scope. A job seen only as a panel member is not listed
    (the panel member's keys do not include ``jobs.view``)."""
    counts = (
        Application.objects.filter(job_post=OuterRef("pk"))
        .order_by()
        .values("job_post")
        .annotate(total=Count("pk"))
        .values("total")
    )
    qs = (
        staff_jobs(ctx)
        .select_related("company", "department", "hiring_manager")
        .prefetch_related("locations")
        .annotate(applications_count=Coalesce(Subquery(counts, output_field=IntegerField()), 0))
    )
    return qs


def job_row(job: JobPost) -> dict:
    return {
        "id": str(job.pk),
        "title": job.title,
        "slug": job.slug,
        "state": job.state,
        "department_id": str(job.department_id),
        "department_name": job.department.name,
        "locations": sorted(loc.name for loc in job.locations.all()),
        "openings": job.openings,
        "hired_count": job.hired_count,
        "hiring_manager_name": job.hiring_manager.full_name if job.hiring_manager else None,
        "closing_at": job.closing_at,
        "closing_date": closing_date_of(job),
        "applications_count": getattr(job, "applications_count", 0),
        "updated_at": job.updated_at,
        # the careers link, so the grid can offer "Copy link" (same value as the job detail)
        "public_url": public_url(job),
    }


# --- detail ---


def _person(user) -> dict | None:
    return {"id": str(user.pk), "full_name": user.full_name} if user is not None else None


def detail_queryset() -> QuerySet[JobPost]:
    return JobPost.objects.select_related(
        "company", "department", "employment_type", "hiring_manager", "created_by", "requisition"
    ).prefetch_related("locations", "recruiters", "panel")


def load_detail(job_id) -> JobPost:
    return detail_queryset().get(pk=job_id)


def review_entry(review: JobReview) -> dict:
    return {
        "id": str(review.pk),
        "action": review.action,
        "comment": review.comment,
        "actor_name": review.actor.full_name if review.actor else "System",
        "at": review.created_at,
    }


def review_trail(job: JobPost, limit: int = 50) -> list[dict]:
    reviews = (
        JobReview.objects.filter(job_post=job)
        .select_related("actor")
        .order_by("-created_at", "-id")
    )
    return [review_entry(r) for r in reviews[:limit]]


def details_missing(job: JobPost) -> list[str]:
    """Tab-1 fields a post needs before it goes for review (AS-128). The readiness *codes* of
    CONTRACTS section 10 stay as they are; these field names travel as ``fieldErrors.details``."""
    missing = []
    if job.requisition_id is None:
        missing.append("requisition")
    if is_blank_html(job.description):
        missing.append("description")
    return missing


def edit_status(ctx, job: JobPost, keys: frozenset[str]) -> tuple[bool, str]:
    if "jobs.create" not in keys:
        return False, "You can view this job post but not change it."
    if job.state == "in_review":
        return False, "This post is in review. It can be edited again once it is sent back."
    if job.state == "closed":
        return False, "This post is closed. Reopen it, or clone it to start a new one."
    if job.state == "archived":
        return False, "This post is archived."
    return True, ""


def allowed_actions(ctx, job: JobPost, keys: frozenset[str]) -> tuple[list[str], dict[str, str]]:
    actions: list[str] = []
    notes: dict[str, str] = {}
    for action in ACTIONS_BY_STATE.get(job.state, ()):
        if ACTION_KEY[action] not in keys:
            continue
        if action == "approve":
            reason = approval_blocked_reason(job, ctx)
            if reason:
                notes["approve"] = reason
                continue
        actions.append(action)
    if "clone" in ACTION_KEY and ACTION_KEY["clone"] in keys:
        actions.append("clone")
    return actions, notes


def is_panel_member(ctx, job: JobPost) -> bool:
    return ctx.user is not None and any(u.pk == ctx.user.pk for u in job.panel.all())


def job_detail(ctx, job: JobPost) -> dict:
    """The payload of ``GET jobs/<id>`` (``JobDetail`` in ``api/hooks/jobs.ts``). ``job`` comes
    from ``detail_queryset`` so relations are prefetched."""
    keys = job_permissions(ctx, job)
    editable, why_not = edit_status(ctx, job, keys)
    actions, notes = allowed_actions(ctx, job, keys)
    missing = job_readiness_missing(job)
    details = details_missing(job)
    last = (
        JobReview.objects.filter(job_post=job)
        .select_related("actor")
        .order_by("-created_at")
        .first()
    )
    req = job.requisition
    # A person who sits on the panel only (no jobs.view) sees what a candidate would: no budget
    # or requisition data, and the salary only when it is shown publicly (CONTRACTS 6.3).
    panel_only = "jobs.view" not in keys and is_panel_member(ctx, job)
    show_pay = not panel_only or job.show_salary
    return {
        "id": str(job.pk),
        "company_slug": job.company.slug,
        "title": job.title,
        "slug": job.slug,
        "state": job.state,
        "requisition": (
            {
                "id": str(req.pk),
                "number": req.number,
                "role_title": req.role_title,
                "openings": req.openings,
                "reason": req.reason,  # never the former employee: that stays on requisitions
            }
            if req and not panel_only
            else None
        ),
        "department": {"id": str(job.department_id), "name": job.department.name},
        "locations": sorted(
            ({"id": str(loc.pk), "name": loc.name} for loc in job.locations.all()),
            key=lambda x: x["name"].lower(),
        ),
        "employment_type": (
            {"id": str(job.employment_type_id), "name": job.employment_type.name}
            if job.employment_type
            else None
        ),
        "exp_min": {"years": job.exp_min_years, "months": job.exp_min_months},
        "exp_max": (
            {"years": job.exp_max_years, "months": job.exp_max_months}
            if job.exp_max_years is not None
            else None
        ),
        "openings": job.openings,
        "hired_count": job.hired_count,
        "salary_min": job.salary_min if show_pay else None,
        "salary_max": job.salary_max if show_pay else None,
        "show_salary": job.show_salary,
        "description": sanitize_job_text(job.description),
        "responsibilities": sanitize_job_text(job.responsibilities),
        "requirements": sanitize_job_text(job.requirements),
        "skills": list(job.skills or []),
        "hiring_manager": _person(job.hiring_manager),
        "recruiters": sorted(
            (_person(u) for u in job.recruiters.all()), key=lambda x: x["full_name"].lower()
        ),
        "panel": sorted(
            (_person(u) for u in job.panel.all()), key=lambda x: x["full_name"].lower()
        ),
        "score_max": float(job.score_max),
        "rounds": list(job.rounds or []),
        "default_sender_id": str(job.default_sender_id) if job.default_sender_id else None,
        "stage_template_id": str(job.stage_template_id) if job.stage_template_id else None,
        "visibility": job.visibility,
        "one_application_per_email": job.one_application_per_email,
        "confirmation_message": job.confirmation_message,
        "closing_at": job.closing_at,
        "closing_date": closing_date_of(job),
        "published_at": job.published_at,
        "public_url": public_url(job),
        "created_by": _person(job.created_by),
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "last_review": review_entry(last) if last else None,
        "readiness": {"ready": not missing and not details, "missing": missing, "details": details},
        "actions": actions,
        "action_notes": notes,
        "editable": editable,
        "read_only_reason": why_not,
        "panel_only": panel_only,
    }


def is_live(job: JobPost) -> bool:
    return job.state in LIVE_STATES


def get_job_for_view(ctx, job_id) -> JobPost:
    """The job with its relations loaded, for ``GET jobs/<id>``. Allowed with ``jobs.view`` on the
    job, and read-only to a person who sits on its panel (brief: "view only for panel jobs").
    Another company's job, or one outside the user's scope, is ``NOT_FOUND``."""
    job = visible_jobs(ctx).filter(pk=job_id).first()
    if job is None:
        raise NotFound("We could not find that job.")
    job = detail_queryset().get(pk=job.pk)
    if "jobs.view" not in job_permissions(ctx, job) and not is_panel_member(ctx, job):
        raise Forbidden("You do not have permission to view this job.")
    return job
