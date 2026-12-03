"""Pick the pipeline stage template of a job (H01, U23).

``PUT jobs/<id>/stage-template`` with ``{"stageTemplateId": <id> | null}`` (null = use the company
default). This is the only jobs file U23 adds (the jobs app has no owner in W3).

Rules: the job must be visible with ``jobs.create`` and editable; the template must be the
company's (another company's id is ``NOT_FOUND``); the change is refused (409 ``STATE_NOT_ALLOWED``)
while an open application of the job sits in a custom stage the new pipeline lacks. Choosing the
template the job already has is a no-op (no event, no new ``updated_at``).
"""

from __future__ import annotations

from django.db import transaction

from apps.jobs.models import JobPost
from apps.jobs.services.common import lock_job_for_edit
from apps.stages.selectors import (
    CUSTOM_PREFIX,
    company_stages,
    custom_keys_allowed,
    get_template,
)
from apps.stages.services.common import occupied_by_open
from core.errors import StateNotAllowed
from core.events import record_event


def set_stage_template(
    ctx, job_id, template_id, *, expected_updated_at=None, request=None
) -> JobPost:
    with transaction.atomic():
        job = lock_job_for_edit(ctx, job_id, expected_updated_at=expected_updated_at)
        template = get_template(ctx.company, template_id) if template_id is not None else None
        old_id = job.stage_template_id
        new_id = template.pk if template is not None else None
        if old_id == new_id:
            return job
        job.stage_template = template
        job.updated_by = ctx.actor
        job.save(update_fields=["stage_template", "updated_by", "updated_at"])

        occupied = occupied_by_open(ctx.company, job_ids=[job.pk]).get(job.pk, {})
        if occupied:
            job = JobPost.objects.select_related("company", "stage_template").get(pk=job.pk)
            allowed = custom_keys_allowed(job)
            names = {
                f"{CUSTOM_PREFIX}{pk}": name
                for pk, name in company_stages(ctx.company).values_list("pk", "name")
            }
            for key, count in occupied.items():
                if key not in allowed:
                    plural = count != 1
                    raise StateNotAllowed(
                        f"{count} open application{'s' if plural else ''} "
                        f'{"are" if plural else "is"} in "{names.get(key, "a custom stage")}", '
                        "which the new template does not have. Move "
                        f"{'them' if plural else 'it'} to another stage first."
                    )
        record_event(
            event_type="stages.job.template_changed",
            actor=ctx.actor,
            company=ctx.company,
            subject=job,
            payload={
                "before": {"stage_template_id": str(old_id) if old_id else None},
                "after": {"stage_template_id": str(new_id) if new_id else None},
            },
            request=request,
            source=ctx.source,
        )
    return JobPost.objects.get(pk=job.pk)
