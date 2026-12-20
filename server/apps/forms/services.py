"""Application form of a job post: draft, publish, versions, templates (U13).

* The draft (``Form.draft_schema``) is created on first open from the company's default block and
  saved while people type. Saving never touches a version.
* ``publish_form`` copies the draft into ``FormVersion(version_no = n + 1)``. Publishing the same
  draft twice is a 409. A version that an application used is frozen by a database trigger, so
  edits only ever change the draft and the next publish gives new applicants a new version.
* Publishing for an approved, published or paused post sends it back to review
  (``require_re_review``): the post stops accepting applications until it is approved again.
"""

from __future__ import annotations

import copy

from django.db import IntegrityError, transaction

from apps.forms import audit, drafts
from apps.forms.engine import default_application_schema
from apps.forms.models import Form, FormTemplate, FormVersion
from apps.forms.selectors import get_template, latest_version
from apps.jobs.kernel import LIVE_STATES, require_re_review
from apps.jobs.models import JobPost
from core.base_models import check_unchanged
from core.errors import Conflict, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

KIND = "application"
NAME_MAX = 200


def _declaration(ctx) -> str:
    return ctx.company.declaration_text


def _require_editable(job: JobPost) -> None:
    if job.state == "archived":
        raise StateNotAllowed("An archived job post cannot be changed.")


def ensure_form(ctx, job: JobPost, *, request=None) -> Form:
    """The job's form, created from the default block on first use."""
    form = Form.objects.filter(job_post=job).first()
    if form is not None:
        return form
    schema = default_application_schema(_declaration(ctx))
    try:
        with transaction.atomic():
            form = Form.objects.create(
                job_post=job, draft_schema=schema, created_by=ctx.actor, updated_by=ctx.actor
            )
            record_event(
                event_type="forms.form.created",
                actor=ctx.actor,
                company=ctx.company,
                subject=form,
                payload={"after": {"job_post": str(job.pk)}},
                request=request,
                source=ctx.source,
            )
    except IntegrityError:  # two tabs opened it at once
        form = Form.objects.get(job_post=job)
    return form


def draft_payload(ctx, job: JobPost, form: Form, notices: list[str] | None = None) -> dict:
    """Wire shape of the draft (CONTRACTS section 3: ``schema`` travels verbatim)."""
    latest = latest_version(form)
    normal = drafts.apply_default_block(form.draft_schema, _declaration(ctx))
    return {
        "job_id": str(job.pk),
        "schema": form.draft_schema,
        "updated_at": form.updated_at,
        "problems": drafts.problems(form.draft_schema, kind=KIND),
        "latest_version": (
            {
                "version_no": latest.version_no,
                "published_at": latest.published_at,
                "used": latest.used,
            }
            if latest
            else None
        ),
        "next_version_no": (latest.version_no + 1) if latest else 1,
        "unpublished_changes": latest is None or latest.schema != normal,
        "job_state": job.state,
        "requires_re_review": job.state in LIVE_STATES,
        "notices": notices or [],
    }


def save_draft(ctx, job: JobPost, schema, *, expected_updated_at=None, request=None) -> dict:
    """Store the draft. Refused: a broken schema or an edit of the locked block (``fieldErrors``
    keyed by schema path). Blank texts and unfinished rules are kept and reported as
    ``problems``."""
    _require_editable(job)
    stored, notices = drafts.prepare(
        schema, kind=KIND, declaration_text=_declaration(ctx), company=ctx.company
    )
    ensure_form(ctx, job, request=request)
    with transaction.atomic():
        form = Form.objects.select_for_update().get(job_post=job)
        check_unchanged(form, expected_updated_at)
        if form.draft_schema != stored:
            before = drafts.question_count(form.draft_schema)
            form.draft_schema = stored
            form.updated_by = ctx.actor
            form.save(update_fields=["draft_schema", "updated_by", "updated_at"])
            # Autosave saves about once a second: record one event a minute per person (AS-174).
            if not audit.recently_recorded(
                event_type="forms.form.draft_saved", subject_id=form.pk, actor=ctx.actor
            ):
                record_event(
                    event_type="forms.form.draft_saved",
                    actor=ctx.actor,
                    company=ctx.company,
                    subject=form,
                    payload={
                        "questions": drafts.question_count(stored),
                        "before": {"questions": before},
                        "after": {"questions": drafts.question_count(stored)},
                    },
                    request=request,
                    source=ctx.source,
                )
    return draft_payload(ctx, job, form, notices)


def publish_form(ctx, job: JobPost, *, request=None) -> dict:
    """Publish the draft as the next version. A second publish of the same draft is 409
    ``CONFLICT`` ("No changes since version n")."""
    with transaction.atomic():
        locked_job = JobPost.objects.select_for_update().get(pk=job.pk)
        _require_editable(locked_job)
        ensure_form(ctx, locked_job, request=request)
        form = Form.objects.select_for_update().get(job_post=locked_job)
        schema = drafts.apply_default_block(form.draft_schema, _declaration(ctx))
        drafts.require_publishable(schema, kind=KIND)
        latest = latest_version(form)
        if latest is not None and latest.schema == schema:
            raise Conflict(f"No changes since version {latest.version_no}.")
        version_no = (latest.version_no if latest else 0) + 1
        version = FormVersion.objects.create(
            form=form,
            version_no=version_no,
            schema=copy.deepcopy(schema),
            created_by=ctx.actor,
            updated_by=ctx.actor,
        )
        if form.draft_schema != schema:  # company declaration wording moved on
            form.draft_schema = schema
            form.updated_by = ctx.actor
            form.save(update_fields=["draft_schema", "updated_by", "updated_at"])
        re_review = locked_job.state in LIVE_STATES
        record_event(
            event_type="forms.form.published",
            actor=ctx.actor,
            company=ctx.company,
            subject=form,
            payload={
                "version_no": version_no,
                "questions": drafts.question_count(schema),
                "re_review": re_review,
            },
            request=request,
            source=ctx.source,
        )
        if re_review:
            require_re_review(
                job_id=locked_job.pk,
                reason=f"Application form changed (version {version_no}).",
                ctx=ctx,
                request=request,
            )
        state = JobPost.objects.values_list("state", flat=True).get(pk=locked_job.pk)
    return {
        "version_no": version.version_no,
        "published_at": version.published_at,
        "used": version.used,
        "re_review": re_review,
        "job_state": state,
    }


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


def template_payload(template: FormTemplate, *, with_schema: bool = False, ctx=None) -> dict:
    payload = {
        "id": str(template.pk),
        "name": template.name,
        "kind": template.kind,
        "questions": drafts.question_count(template.schema),
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }
    if with_schema:
        payload["schema"] = drafts.apply_default_block(template.schema, _declaration(ctx))
    return payload


def create_template(ctx, *, name, schema, request=None) -> FormTemplate:
    """Save a form as a company template. The name is the natural key: a second template with
    the same name (any capitals) is 409 ``CONFLICT``."""
    clean_name = _tidy_name(name)
    stored, _ = drafts.prepare(
        schema, kind=KIND, declaration_text=_declaration(ctx), company=ctx.company
    )
    with transaction.atomic():
        if FormTemplate.objects.filter(
            company=ctx.company, kind=KIND, name__iexact=clean_name
        ).exists():
            raise Conflict("A template with that name already exists.")
        try:
            with transaction.atomic():
                template = FormTemplate.objects.create(
                    company=ctx.company,
                    kind=KIND,
                    name=clean_name,
                    schema=stored,
                    created_by=ctx.actor,
                    updated_by=ctx.actor,
                )
        except IntegrityError:
            raise Conflict("A template with that name already exists.") from None
        record_event(
            event_type="forms.formtemplate.created",
            actor=ctx.actor,
            company=ctx.company,
            subject=template,
            payload={"name": template.name, "questions": drafts.question_count(stored)},
            request=request,
            source=ctx.source,
        )
    return template


def start_from_template(
    ctx, job: JobPost, template_id, *, expected_updated_at=None, request=None
) -> dict:
    """Replace the draft with a template (the default block is re-applied)."""
    _require_editable(job)
    template = get_template(ctx.company, template_id)
    if template is None:
        raise NotFound("We could not find that template.")
    # A stored template may predate a rule: run the same hard checks as any save.
    schema, _ = drafts.prepare(
        template.schema, kind=KIND, declaration_text=_declaration(ctx), company=ctx.company
    )
    ensure_form(ctx, job, request=request)
    with transaction.atomic():
        form = Form.objects.select_for_update().get(job_post=job)
        check_unchanged(form, expected_updated_at)
        before = drafts.question_count(form.draft_schema)
        if form.draft_schema != schema:
            form.draft_schema = schema
            form.updated_by = ctx.actor
            form.save(update_fields=["draft_schema", "updated_by", "updated_at"])
            record_event(
                event_type="forms.form.draft_from_template",
                actor=ctx.actor,
                company=ctx.company,
                subject=form,
                payload={
                    "template_id": str(template.pk),
                    "before": {"questions": before},
                    "after": {"questions": drafts.question_count(schema)},
                },
                request=request,
                source=ctx.source,
            )
    return draft_payload(ctx, job, form)
