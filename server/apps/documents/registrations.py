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


def _submission_file_access(ctx, document, action: str) -> bool:
    """A candidate's uploaded document (owner = its checklist item): whoever may view the
    documents of that application (``documents.view`` holders on the job, and its panel members);
    printing also needs the application print key."""
    from django.core.exceptions import ValidationError

    from apps.applications.scoping import visible_applications
    from apps.documents.models import DocumentSubmission

    if ctx is None or getattr(ctx, "company", None) is None:
        return False
    if document.company_id != ctx.company.pk or document.owner_id is None:
        return False
    try:
        application_ids = DocumentSubmission.objects.filter(
            pk=document.owner_id,
            documents=document,  # a removed file is no longer on its item: nobody sees it
            request__application__company_id=ctx.company.pk,
        ).values("request__application_id")
        if not application_ids:
            return False
        if not (
            visible_applications(ctx, need="documents.view").filter(pk__in=application_ids).exists()
        ):
            return False
        if action == "print":
            return (
                visible_applications(ctx, need="applications.print")
                .filter(pk__in=application_ids)
                .exists()
            )
        return True
    except (ValueError, TypeError, ValidationError):
        return False


def _documents_section(application):
    from apps.documents import candidate_service

    return candidate_service.section(application)


registries.job_readiness.register("documents", checklist_ready)
registries.job_clone_hooks.register("documents", clone_checklist)
registries.document_access.register("documents.submission", _submission_file_access)
registries.status_sections.register(
    "documents",
    _documents_section,
    order=20,
    fields=(
        "requestId",
        "state",
        "dueDate",
        "overdue",
        "canEdit",
        "canSubmit",
        "schema",
        "answers",
        "itemStatus",
    ),
)
