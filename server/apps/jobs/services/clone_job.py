"""Clone a job post (F08): details, panel, scoring and settings, plus whatever the registered
clone hooks copy (form, test set, checklist, offer template). Not the dates, the requisition or
the status: the clone is a draft with no requisition, the user picks an approved one next.

Everything runs in one transaction, so a failing hook leaves no half-built clone behind."""

from __future__ import annotations

from django.db import IntegrityError, transaction

from apps.jobs.kernel import run_clone_hooks
from apps.jobs.models import JobPost
from apps.jobs.scoping import get_job_for
from apps.jobs.services.create_job import base_slug, unique_slug
from core.base_models import snapshot
from core.errors import Conflict
from core.events import record_event

COPY_SUFFIX = " (copy)"


def clone_job(ctx, job_id, *, request=None) -> JobPost:
    with transaction.atomic():
        source = get_job_for(ctx, job_id, need="jobs.create")
        source = JobPost.objects.select_related("company").get(pk=source.pk)
        title = f"{source.title[: 200 - len(COPY_SUFFIX)]}{COPY_SUFFIX}"
        for _attempt in range(5):  # a concurrent clone can take the slug between check and insert
            slug = unique_slug(ctx.company, base_slug(source.title))
            try:
                with transaction.atomic():
                    new = JobPost.objects.create(
                        company=ctx.company,
                        requisition=None,
                        title=title,
                        slug=slug,
                        department=source.department,
                        employment_type=source.employment_type,
                        exp_min_years=source.exp_min_years,
                        exp_min_months=source.exp_min_months,
                        exp_max_years=source.exp_max_years,
                        exp_max_months=source.exp_max_months,
                        openings=source.openings,
                        salary_min=source.salary_min,
                        salary_max=source.salary_max,
                        show_salary=source.show_salary,
                        description=source.description,
                        responsibilities=source.responsibilities,
                        requirements=source.requirements,
                        skills=list(source.skills or []),
                        hiring_manager=source.hiring_manager,
                        score_max=source.score_max,
                        rounds=[dict(r) for r in (source.rounds or [])],
                        default_sender_id=source.default_sender_id,
                        stage_template=source.stage_template,
                        visibility=source.visibility,
                        one_application_per_email=source.one_application_per_email,
                        confirmation_message=source.confirmation_message,
                        state="draft",
                        created_by=ctx.actor,
                        updated_by=ctx.actor,
                    )
                break
            except IntegrityError:
                continue
        else:
            raise Conflict("Could not reserve a link for the copy. Try again.")
        new.locations.set(source.locations.all())
        new.recruiters.set(source.recruiters.all())
        new.panel.set(source.panel.all())
        run_clone_hooks(source_job=source, new_job=new, ctx=ctx)
        record_event(
            event_type="jobs.job.cloned",
            actor=ctx.actor,
            company=ctx.company,
            subject=new,
            payload={
                "source_id": str(source.pk),
                "source_title": source.title,
                "after": snapshot(new, ["title", "slug", "department", "openings", "panel"]),
            },
            request=request,
            source=ctx.source,
        )
    return new
