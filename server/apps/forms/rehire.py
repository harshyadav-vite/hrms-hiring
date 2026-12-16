"""Rehire job defaults on the forms side (v1.6, U57).

* ``create_standard_form`` (``POST settings/rehire-defaults/standard-form``, needs
  ``jobs.defaults.manage``) makes the company's "Rehire - short form" application template
  when it does not exist and selects it as the rehire default. Running it twice leaves one
  template and one selection.
* ``apply_rehire_form`` is this app's ``job_create_hooks`` provider: a job made from a rehire
  requisition gets its form *draft* from the chosen template (default block re-applied). It never
  replaces a form that already exists, so running it twice changes nothing.
"""

from __future__ import annotations

import copy

from django.db import IntegrityError, transaction

from apps.forms import drafts
from apps.forms.engine import default_application_schema
from apps.forms.models import Form, FormTemplate
from apps.jobs.models import RehireDefaults
from apps.jobs.services.rehire_defaults import KEY, get_rehire_defaults, is_rehire
from core.errors import Forbidden, ValidationFailed
from core.events import record_event

STANDARD_NAME = "Rehire - short form"


def standard_schema(declaration_text: str) -> dict:
    """The default block (name, email, phone, resume, declaration: locked) plus the two things a
    returning employee is asked: the former employee ID and the notice period."""
    schema = default_application_schema(declaration_text)
    extras = [
        {
            "id": "qformerempid",
            "type": "short_text",
            "label": "Former employee ID",
            "required": False,
            "pii": "pii",
            "validation": {"maxLength": 50},
        },
        {
            "id": "qnoticeperiod",
            "type": "short_text",
            "label": "Notice period",
            "help": "For example: immediate, 30 days",
            "required": False,
            "pii": "none",
            "validation": {"maxLength": 100},
        },
    ]
    # the five locked questions stay first; the extras follow them
    schema["sections"][0]["items"].extend(extras)
    return schema


def create_standard_form(ctx, *, request=None) -> tuple[RehireDefaults, bool]:
    """Returns ``(defaults_row, template_created)``."""
    if not ctx.has(KEY):
        raise Forbidden("You do not have permission to change the rehire defaults.")
    declaration = ctx.company.declaration_text
    stored, _ = drafts.prepare(
        standard_schema(declaration), kind="application", declaration_text=declaration
    )
    with transaction.atomic():
        row = get_rehire_defaults(ctx.company, actor=ctx.actor, lock=True)
        template = FormTemplate.objects.filter(
            company=ctx.company, kind="application", name__iexact=STANDARD_NAME
        ).first()
        created = template is None
        if created:
            try:
                with transaction.atomic():
                    template = FormTemplate.objects.create(
                        company=ctx.company,
                        kind="application",
                        name=STANDARD_NAME,
                        schema=stored,
                        created_by=ctx.actor,
                        updated_by=ctx.actor,
                    )
            except IntegrityError:
                raise ValidationFailed("Could not create the form. Try again.") from None
            record_event(
                event_type="forms.formtemplate.created",
                actor=ctx.actor,
                company=ctx.company,
                subject=template,
                payload={"name": template.name, "questions": drafts.question_count(stored)},
                request=request,
                source=ctx.source,
            )
        if row.form_template_id != template.pk:
            before = str(row.form_template_id) if row.form_template_id else None
            row.form_template = template
            row.updated_by = ctx.actor
            row.save(update_fields=["form_template", "updated_by", "updated_at"])
            record_event(
                event_type="jobs.rehire_defaults.updated",
                actor=ctx.actor,
                company=ctx.company,
                subject=row,
                payload={
                    "before": {"form_template_id": before},
                    "after": {"form_template_id": str(template.pk)},
                },
                request=request,
                source=ctx.source,
            )
    return row, created


def apply_rehire_form(*, job, requisition, ctx, request=None) -> None:
    if not is_rehire(requisition):
        return
    row = (
        RehireDefaults.objects.filter(company_id=job.company_id)
        .select_related("form_template")
        .first()
    )
    template = row.form_template if row is not None else None
    if template is None or template.company_id != job.company_id or template.kind != "application":
        return
    if Form.objects.filter(job_post=job).exists():
        return
    # Same as cloning a job: the template's questions with the default block re-applied. (A
    # template saved before a rule existed still opens; publishing runs the full checks.)
    schema = drafts.apply_default_block(
        copy.deepcopy(template.schema), ctx.company.declaration_text
    )
    form = Form.objects.create(
        job_post=job, draft_schema=schema, created_by=ctx.actor, updated_by=ctx.actor
    )
    record_event(
        event_type="forms.form.rehire_default_applied",
        actor=ctx.actor,
        company=ctx.company,
        subject=form,
        payload={
            "template_id": str(template.pk),
            "after": {"job_post": str(job.pk), "questions": drafts.question_count(schema)},
        },
        request=request,
        source=ctx.source,
    )
