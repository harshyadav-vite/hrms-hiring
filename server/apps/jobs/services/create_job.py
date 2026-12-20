"""Create a job post from an approved requisition (F03: openings across non-archived posts must
not exceed the requisition's)."""

from __future__ import annotations

import re

from django.db import IntegrityError, transaction
from django.utils.text import slugify

from apps.jobs.models import JobPost
from apps.jobs.selectors import requisition_visible, used_openings
from apps.requisitions.models import Requisition
from core import registries
from core.base_models import snapshot
from core.errors import Conflict, Forbidden, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

MAX_SLUG = 100
MAX_OPENINGS = 10_000
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def base_slug(title: str) -> str:
    return slugify(title or "")[:MAX_SLUG].strip("-") or "job"


def unique_slug(company, base: str, *, exclude_pk=None) -> str:
    """``base``, or ``base-2``, ``base-3`` ... the first not used by another post of the company."""
    taken = JobPost.objects.filter(company=company)
    if exclude_pk is not None:
        taken = taken.exclude(pk=exclude_pk)
    used = set(taken.filter(slug__startswith=base[: MAX_SLUG - 8]).values_list("slug", flat=True))
    if base not in used:
        return base
    n = 2
    while True:
        suffix = f"-{n}"
        candidate = f"{base[: MAX_SLUG - len(suffix)]}{suffix}"
        if candidate not in used:
            return candidate
        n += 1


def needs_named_manager(ctx, department_id) -> bool:
    """A hiring manager (no all-jobs role) who creates or moves a post into a department outside
    their own would lose sight of it (E05); they become its named hiring manager (AS-171)."""
    if ctx.user is None or ctx.roles & {"technical_admin", "hr_admin", "recruiter"}:
        return False
    return "hiring_manager" in ctx.roles and department_id not in ctx.department_ids


def lock_requisition(ctx, requisition_id, *, require_visible: bool = True) -> Requisition:
    """The requisition of this company, row-locked so two concurrent claims on its openings queue
    up (F03). Not visible to the user -> ``NOT_FOUND`` (never another company's)."""
    req = (
        Requisition.objects.select_for_update()
        .filter(pk=requisition_id, company_id=ctx.company.pk)
        .first()
    )
    if req is None or (require_visible and not requisition_visible(ctx, req)):
        raise NotFound("We could not find that requisition.")
    return req


def check_openings(req: Requisition, wanted: int, *, exclude_job_id=None) -> None:
    """F03. Call with the requisition locked."""
    remaining = req.openings - used_openings(req, exclude_job_id=exclude_job_id)
    if wanted > remaining:
        raise Conflict(
            f"This requisition has {max(remaining, 0)} opening(s) left, "
            f"but this post asks for {wanted}.",
            code="OPENINGS_EXCEEDED",
            field_errors={"openings": [f"Only {max(remaining, 0)} opening(s) are left."]},
        )


def create_job(
    ctx, *, requisition_id, title: str | None = None, openings: int | None = None, request=None
) -> JobPost:
    if not ctx.has("jobs.create"):
        raise Forbidden("You do not have permission to create job posts.")
    title = (title or "").strip()
    with transaction.atomic():
        req = lock_requisition(ctx, requisition_id)
        if req.state != "approved":
            raise StateNotAllowed(
                "A job post can only be created from an approved requisition.",
                field_errors={"requisition_id": ["Choose an approved requisition."]},
            )
        remaining = req.openings - used_openings(req)
        wanted = openings if openings is not None else max(remaining, 1)
        if wanted < 1 or wanted > MAX_OPENINGS:
            raise ValidationFailed(
                "Openings must be at least 1.", field_errors={"openings": ["Enter 1 or more."]}
            )
        check_openings(req, wanted)
        title = title or req.role_title
        base = base_slug(title)
        for _attempt in range(5):  # a concurrent create can take the slug between check and insert
            slug = unique_slug(ctx.company, base)
            try:
                with transaction.atomic():
                    job = JobPost.objects.create(
                        company=ctx.company,
                        requisition=req,
                        title=title,
                        slug=slug,
                        department=req.department,
                        openings=wanted,
                        hiring_manager=(
                            ctx.actor if needs_named_manager(ctx, req.department_id) else None
                        ),
                        created_by=ctx.actor,
                        updated_by=ctx.actor,
                    )
                break
            except IntegrityError:
                continue
        else:
            raise Conflict("Could not reserve a link for this post. Try again.")
        record_event(
            event_type="jobs.job.created",
            actor=ctx.actor,
            company=ctx.company,
            subject=job,
            payload={
                "after": snapshot(job, ["title", "slug", "requisition", "department", "openings"]),
                "requisition_number": req.number,
            },
            request=request,
            source=ctx.source,
        )
        # Providers (jobs: rehire visibility and pipeline; forms: rehire form draft) run in this
        # transaction, so a failure leaves no half-made job. Each one is idempotent.
        for _name, hook in registries.job_create_hooks.items():
            hook(job=job, requisition=req, ctx=ctx, request=request)
    return job
