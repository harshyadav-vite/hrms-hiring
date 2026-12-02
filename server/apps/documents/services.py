"""Document checklist of a job post and company checklist templates (U13).

The checklist is a ``kind: "checklist"`` form schema (CONTRACTS section 7): file, short text, date
and yes/no items only, files up to 10 MB. It is saved with the job. Until a candidate has been sent
a request the single row is edited in place; after that every change is a new ``version_no`` so
earlier requests keep what they were sent (U22 snapshots the schema into the request).
"""

from __future__ import annotations

from django.db import IntegrityError, transaction

from apps.documents import selectors
from apps.documents.models import ChecklistTemplate, DocumentChecklist
from apps.forms import audit, drafts
from apps.jobs.models import JobPost
from core.base_models import check_unchanged
from core.errors import Conflict, NotFound, StaleWrite, StateNotAllowed, ValidationFailed
from core.events import record_event

KIND = "checklist"
NAME_MAX = 200
UNSET = object()  # ``expected_updated_at`` not sent at all: no stale check


def _require_editable(job: JobPost) -> None:
    if job.state == "archived":
        raise StateNotAllowed("An archived job post cannot be changed.")


def checklist_payload(job: JobPost, checklist: DocumentChecklist | None) -> dict:
    schema = checklist.schema if checklist else selectors.empty_checklist_schema()
    return {
        "job_id": str(job.pk),
        "schema": schema,
        "version_no": checklist.version_no if checklist else None,
        "updated_at": checklist.updated_at if checklist else None,
        "item_count": selectors.item_count(schema),
        "problems": drafts.problems(schema, kind=KIND),
        "has_requests": selectors.has_requests(job),
    }


def save_checklist(ctx, job: JobPost, schema, *, expected_updated_at=UNSET, request=None) -> dict:
    """Save the checklist. A broken schema (wrong item type, file limits, bad ids) is refused with
    ``fieldErrors`` keyed by schema path; blank labels are kept and reported as ``problems``.
    The same body twice changes nothing. ``expected_updated_at=None`` means "I saw no checklist
    yet": if one exists by now (another tab saved first) the save is 409 ``STALE_WRITE``; leaving
    it out skips the check."""
    _require_editable(job)
    stored, _ = drafts.prepare(schema, kind=KIND)
    with transaction.atomic():
        locked = JobPost.objects.select_for_update().get(pk=job.pk)
        current = selectors.job_checklist(locked)
        if current is None:
            try:
                with transaction.atomic():
                    current = DocumentChecklist.objects.create(
                        job_post=locked,
                        schema=stored,
                        version_no=1,
                        created_by=ctx.actor,
                        updated_by=ctx.actor,
                    )
            except IntegrityError:  # (job_post, version_no) is unique: someone else got there
                raise StaleWrite(
                    "The checklist was created by someone else while you were editing. "
                    "Refresh to see it, then try again."
                ) from None
            _record(ctx, current, before=None, request=request)
        else:
            if expected_updated_at is None:
                raise StaleWrite(
                    "The checklist was created by someone else while you were editing. "
                    "Refresh to see it, then try again."
                )
            if expected_updated_at is not UNSET:
                check_unchanged(current, expected_updated_at)
            if current.schema != stored:
                before = current.schema
                if selectors.has_requests(locked):
                    current = DocumentChecklist.objects.create(
                        job_post=locked,
                        schema=stored,
                        version_no=current.version_no + 1,
                        created_by=ctx.actor,
                        updated_by=ctx.actor,
                    )
                    _record(ctx, current, before=before, request=request)
                else:
                    current.schema = stored
                    current.updated_by = ctx.actor
                    current.save(update_fields=["schema", "updated_by", "updated_at"])
                    # In-place autosaves: one event a minute per person (AS-147).
                    if not audit.recently_recorded(
                        event_type="documents.checklist.saved",
                        subject_id=current.pk,
                        actor=ctx.actor,
                    ):
                        _record(ctx, current, before=before, request=request)
    return checklist_payload(locked, current)


def _record(ctx, checklist: DocumentChecklist, *, before, request) -> None:
    record_event(
        event_type="documents.checklist.saved",
        actor=ctx.actor,
        company=ctx.company,
        subject=checklist,
        payload={
            "version_no": checklist.version_no,
            "before": {"items": selectors.item_count(before)} if before is not None else None,
            "after": {"items": selectors.item_count(checklist.schema)},
        },
        request=request,
        source=ctx.source,
    )


# --- templates ---


def _tidy_name(value) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise ValidationFailed(
            "Give the template a name.", field_errors={"name": ["This is required."]}
        )
    if len(name) > NAME_MAX:
        raise ValidationFailed(
            f"Use {NAME_MAX} characters or fewer.",
            field_errors={"name": [f"Use {NAME_MAX} characters or fewer."]},
        )
    return name


def template_payload(template: ChecklistTemplate, *, with_schema: bool = False) -> dict:
    payload = {
        "id": str(template.pk),
        "name": template.name,
        "items": selectors.item_count(template.schema),
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }
    if with_schema:
        payload["schema"] = template.schema
    return payload


def _name_taken(ctx, name: str, *, exclude_pk=None) -> bool:
    qs = ChecklistTemplate.objects.filter(company=ctx.company, name__iexact=name)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


def create_template(ctx, *, name, schema, request=None) -> ChecklistTemplate:
    """Save a checklist as a company template. The name is the natural key: the same name again
    (any capitals) is 409 ``CONFLICT``."""
    clean = _tidy_name(name)
    stored, _ = drafts.prepare(schema, kind=KIND)
    with transaction.atomic():
        if _name_taken(ctx, clean):
            raise Conflict("A checklist template with that name already exists.")
        try:
            with transaction.atomic():
                template = ChecklistTemplate.objects.create(
                    company=ctx.company,
                    name=clean,
                    schema=stored,
                    created_by=ctx.actor,
                    updated_by=ctx.actor,
                )
        except IntegrityError:
            raise Conflict("A checklist template with that name already exists.") from None
        record_event(
            event_type="documents.checklisttemplate.created",
            actor=ctx.actor,
            company=ctx.company,
            subject=template,
            payload={"name": clean, "items": selectors.item_count(stored)},
            request=request,
            source=ctx.source,
        )
    return template


def _locked_template(ctx, template_id) -> ChecklistTemplate:
    template = (
        ChecklistTemplate.objects.select_for_update()
        .filter(company=ctx.company, pk=template_id)
        .first()
    )
    if template is None:
        raise NotFound("We could not find that template.")
    return template


def update_template(
    ctx, template_id, *, name=None, schema=None, expected_updated_at=None, request=None
) -> ChecklistTemplate:
    new_name = _tidy_name(name) if name is not None else None
    new_schema = drafts.prepare(schema, kind=KIND)[0] if schema is not None else None
    with transaction.atomic():
        template = _locked_template(ctx, template_id)
        check_unchanged(template, expected_updated_at)
        before = {"name": template.name, "items": selectors.item_count(template.schema)}
        changed = False
        if new_name is not None and new_name != template.name:
            if _name_taken(ctx, new_name, exclude_pk=template.pk):
                raise Conflict("A checklist template with that name already exists.")
            template.name = new_name
            changed = True
        if new_schema is not None and new_schema != template.schema:
            template.schema = new_schema
            changed = True
        if changed:
            template.updated_by = ctx.actor
            try:
                with transaction.atomic():
                    template.save()
            except IntegrityError:
                raise Conflict("A checklist template with that name already exists.") from None
            record_event(
                event_type="documents.checklisttemplate.updated",
                actor=ctx.actor,
                company=ctx.company,
                subject=template,
                payload={
                    "before": before,
                    "after": {
                        "name": template.name,
                        "items": selectors.item_count(template.schema),
                    },
                },
                request=request,
                source=ctx.source,
            )
    return template


def delete_template(ctx, template_id, *, request=None) -> None:
    with transaction.atomic():
        template = _locked_template(ctx, template_id)
        payload = {"name": template.name, "items": selectors.item_count(template.schema)}
        record_event(
            event_type="documents.checklisttemplate.deleted",
            actor=ctx.actor,
            company=ctx.company,
            subject=template,
            payload=payload,
            request=request,
            source=ctx.source,
        )
        template.delete()
