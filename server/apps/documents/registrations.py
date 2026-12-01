"""Registry hooks of the documents app (imported by ``DocumentsConfig.ready``)."""

from __future__ import annotations

import copy

from apps.documents import selectors
from apps.documents.models import DocumentChecklist
from apps.forms import drafts
from core import registries
from core.events import record_event

MISSING = "CHECKLIST_MISSING"
INVALID = "CHECKLIST_INVALID"


def checklist_ready(job) -> list[str]:
    """A job post needs a checklist with at least one item before it goes for review; an item the
    engine would refuse (for example a blank label) would reach candidates broken, so it is
    ``CHECKLIST_INVALID``."""
    checklist = selectors.job_checklist(job)
    if checklist is None or selectors.item_count(checklist.schema) == 0:
        return [MISSING]
    return [INVALID] if drafts.problems(checklist.schema, kind="checklist") else []


def clone_checklist(*, source_job, new_job, ctx) -> None:
    """Cloning a job copies its current checklist as version 1 of the new job (F08)."""
    source = selectors.job_checklist(source_job)
    if source is None or DocumentChecklist.objects.filter(job_post=new_job).exists():
        return
    copied = DocumentChecklist.objects.create(
        job_post=new_job,
        schema=copy.deepcopy(source.schema),
        version_no=1,
        created_by=ctx.actor,
        updated_by=ctx.actor,
    )
    record_event(
        event_type="documents.checklist.cloned",
        actor=ctx.actor,
        company=ctx.company,
        subject=copied,
        payload={
            "source_job_post": str(source_job.pk),
            "items": selectors.item_count(copied.schema),
        },
        source=ctx.source,
    )


registries.job_readiness.register("documents", checklist_ready)
registries.job_clone_hooks.register("documents", clone_checklist)
