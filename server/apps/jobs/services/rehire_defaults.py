"""Rehire job defaults (v1.6, U57): the settings page and the create hook.

A job made from a requisition whose reason is ``rehire`` starts with the company's chosen stage
template, visibility (link only unless changed) and application form template. All of it stays
editable on the job. No test set is ever added: no job gets one by itself.

* ``get_rehire_defaults`` reads (and on first read creates) the company's single row.
* ``update_rehire_defaults`` (``jobs.defaults.manage``) replaces the three values. Both template ids
  must belong to the caller's company: anything else is 400 ``VALIDATION_ERROR`` (never a hint that
  another company's row exists). The form template must be an *application* template.
* ``apply_rehire_defaults`` is the ``job_create_hooks`` provider of this app. It runs inside
  ``create_job``'s transaction and is idempotent.

Jobs never import the forms app (forms imports jobs): the form template model is reached through
the foreign key, and the form draft itself is made by the forms app's own create hook.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction

from apps.jobs.models import JOB_VISIBILITIES, JobPost, RehireDefaults
from apps.stages.selectors import company_templates
from core.base_models import check_unchanged
from core.errors import Forbidden, ValidationFailed
from core.events import record_event

KEY = "jobs.defaults.manage"
REHIRE = "rehire"


def form_template_model():
    return RehireDefaults._meta.get_field("form_template").related_model


def get_rehire_defaults(company, *, actor=None, lock: bool = False) -> RehireDefaults:
    """The company's row; a first read creates it with the defaults (link only, no templates)."""
    qs = RehireDefaults.objects.select_for_update() if lock else RehireDefaults.objects
    row = qs.filter(company=company).first()
    if row is not None:
        return row
    try:
        with transaction.atomic():
            RehireDefaults.objects.create(company=company, created_by=actor, updated_by=actor)
    except IntegrityError:  # two first reads at once
        pass
    return qs.get(company=company)


def _own_stage_template(company, template_id):
    if template_id is None:
        return None
    try:
        found = company_templates(company).filter(pk=template_id).first()
    except (ValueError, TypeError):
        found = None
    if found is None:
        raise ValidationFailed(
            "Choose one of your stage templates.",
            field_errors={"stage_template_id": ["Choose one of your stage templates."]},
        )
    return found


def _own_form_template(company, template_id):
    if template_id is None:
        return None
    try:
        found = (
            form_template_model()
            .objects.filter(company=company, kind="application", pk=template_id)
            .first()
        )
    except (ValueError, TypeError):
        found = None
    if found is None:
        raise ValidationFailed(
            "Choose one of your application form templates.",
            field_errors={"form_template_id": ["Choose one of your application form templates."]},
        )
    return found


def _state(row: RehireDefaults) -> dict:
    return {
        "stage_template_id": str(row.stage_template_id) if row.stage_template_id else None,
        "form_template_id": str(row.form_template_id) if row.form_template_id else None,
        "visibility": row.visibility,
    }


def update_rehire_defaults(
    ctx,
    *,
    stage_template_id,
    form_template_id,
    visibility: str,
    expected_updated_at=None,
    request=None,
) -> RehireDefaults:
    if not ctx.has(KEY):
        raise Forbidden("You do not have permission to change the rehire defaults.")
    if visibility not in JOB_VISIBILITIES:
        raise ValidationFailed(
            "Choose who can see the job.", field_errors={"visibility": ["Choose a visibility."]}
        )
    with transaction.atomic():
        stage_template = _own_stage_template(ctx.company, stage_template_id)
        form_template = _own_form_template(ctx.company, form_template_id)
        row = get_rehire_defaults(ctx.company, actor=ctx.actor, lock=True)
        check_unchanged(row, expected_updated_at)
        before = _state(row)
        row.stage_template = stage_template
        row.form_template = form_template
        row.visibility = visibility
        after = _state(row)
        if before == after:
            return row
        row.updated_by = ctx.actor
        row.save(
            update_fields=[
                "stage_template",
                "form_template",
                "visibility",
                "updated_by",
                "updated_at",
            ]
        )
        record_event(
            event_type="jobs.rehire_defaults.updated",
            actor=ctx.actor,
            company=ctx.company,
            subject=row,
            payload={"before": before, "after": after},
            request=request,
            source=ctx.source,
        )
    return row


def is_rehire(requisition) -> bool:
    return requisition is not None and getattr(requisition, "reason", None) == REHIRE


def apply_rehire_defaults(*, job: JobPost, requisition, ctx, request=None) -> None:
    """``job_create_hooks`` provider: visibility and stage template of a rehire job. A missing row
    means the built-in defaults (link only). A template that is gone or is not the company's is
    skipped, so the job falls back to the company default pipeline. Running it twice changes
    nothing and writes one event only."""
    if not is_rehire(requisition):
        return
    row = RehireDefaults.objects.filter(company_id=job.company_id).first()
    visibility = row.visibility if row is not None else "link_only"
    template = None
    if row is not None and row.stage_template_id:
        template = company_templates(job.company).filter(pk=row.stage_template_id).first()
    new_template_id = template.pk if template is not None else None
    if job.visibility == visibility and job.stage_template_id == new_template_id:
        return
    before = {
        "visibility": job.visibility,
        "stage_template_id": str(job.stage_template_id) if job.stage_template_id else None,
    }
    job.visibility = visibility
    job.stage_template = template
    job.save(update_fields=["visibility", "stage_template", "updated_at"])
    record_event(
        event_type="jobs.job.rehire_defaults_applied",
        actor=ctx.actor,
        company=ctx.company,
        subject=job,
        payload={
            "before": before,
            "after": {
                "visibility": visibility,
                "stage_template_id": str(new_template_id) if new_template_id else None,
            },
            "requisition_number": requisition.number,
        },
        request=request,
        source=ctx.source,
    )
