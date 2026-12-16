"""Registry hooks of the forms app (imported by ``FormsConfig.ready``)."""

from __future__ import annotations

import copy

from apps.forms import drafts
from apps.forms.models import Form
from apps.forms.rehire import apply_rehire_form
from core import registries
from core.events import record_event


def clone_form(*, source_job, new_job, ctx) -> None:
    """Cloning a job copies the application form *draft* (never the versions, F08): the clone
    starts at version 1 when it is published. A source that never opened its form copies nothing,
    and the clone gets the default block on first open."""
    source = Form.objects.filter(job_post=source_job).first()
    if source is None or Form.objects.filter(job_post=new_job).exists():
        return
    schema = drafts.apply_default_block(
        copy.deepcopy(source.draft_schema), ctx.company.declaration_text
    )
    form = Form.objects.create(
        job_post=new_job, draft_schema=schema, created_by=ctx.actor, updated_by=ctx.actor
    )
    record_event(
        event_type="forms.job.cloned",
        actor=ctx.actor,
        company=ctx.company,
        subject=form,
        payload={"source_job_post": str(source_job.pk), "questions": drafts.question_count(schema)},
        source=ctx.source,
    )


registries.job_clone_hooks.register("forms", clone_form)
registries.job_create_hooks.register("forms", apply_rehire_form)
