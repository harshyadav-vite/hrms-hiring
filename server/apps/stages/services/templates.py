"""Stage templates (H01): an ordered list that starts with ``applied``, keeps the core order
``applied -> screening -> shortlisted`` and has the company's custom sub-stages anywhere after
``applied``. One template per company is the default (exactly one once any exists). A job picks a
template (``apps.jobs.services.set_stage_template``) or uses the default.

Changing what a template contains, or which template is the default, is refused (409
``STATE_NOT_ALLOWED``) while an open application sits in a custom stage that the resulting
pipeline of its job would no longer have."""

from __future__ import annotations

import uuid

from django.db import IntegrityError, transaction

from apps.jobs.models import JobPost
from apps.stages.models import PipelineStage, StageTemplate, StageTemplateItem
from apps.stages.selectors import (
    CORE_ORDER,
    CUSTOM_PREFIX,
    MAX_CUSTOM_PER_TEMPLATE,
    company_stages,
    company_templates,
    custom_keys_allowed,
    entries_of,
    parse_custom_key,
)
from apps.stages.services.common import occupied_by_open, tidy
from core.base_models import check_unchanged
from core.errors import Conflict, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

NAME_MAX = 120


def _fail(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(
        "Please correct the highlighted fields.", field_errors={field: [message]}
    )


def _clean_name(value) -> str:
    name = tidy(value)
    if not name:
        raise _fail("name", "Enter a name for the template.")
    if len(name) > NAME_MAX:
        raise _fail("name", f"Use {NAME_MAX} characters or fewer.")
    return name


def validate_entries(company, entries, *, keep_inactive: frozenset[str] = frozenset()):
    """Check an ordered list of keys; return the custom ``PipelineStage`` rows in order.

    ``keep_inactive`` are custom keys already in the template: they may stay although the stage is
    switched off. Every refusal is a ``VALIDATION_ERROR`` on ``entries`` (a stage of another company
    is reported exactly like an unknown one)."""
    if not isinstance(entries, list) or not all(isinstance(e, str) for e in entries):
        raise _fail("entries", "Send the stages as an ordered list.")
    if not entries or entries[0] != "applied":
        raise _fail("entries", "A template must start with Applied.")
    if len(entries) > len(CORE_ORDER) + MAX_CUSTOM_PER_TEMPLATE:
        raise _fail("entries", f"Use at most {MAX_CUSTOM_PER_TEMPLATE} custom stages.")
    core_seen = [e for e in entries if not e.startswith(CUSTOM_PREFIX)]
    for key in core_seen:
        if key not in CORE_ORDER:
            raise _fail(
                "entries",
                "Only Applied, Screening, Shortlisted and your own custom stages can be part "
                "of a template.",
            )
    if core_seen != list(CORE_ORDER):
        raise _fail(
            "entries",
            "Applied, Screening and Shortlisted must each appear once, in that order.",
        )
    ids: list[uuid.UUID] = []
    for key in entries:
        if not key.startswith(CUSTOM_PREFIX):
            continue
        pk = parse_custom_key(key)
        if pk is None:
            raise _fail("entries", "One of the custom stages is not valid.")
        if pk in ids:
            raise _fail("entries", "A custom stage can be placed only once.")
        ids.append(pk)
    rows = {s.pk: s for s in company_stages(company).filter(pk__in=ids)}
    ordered: list[PipelineStage] = []
    for pk in ids:
        stage = rows.get(pk)
        if stage is None:
            raise _fail("entries", "One of the custom stages does not exist.")
        if not stage.active and f"{CUSTOM_PREFIX}{pk}" not in keep_inactive:
            raise _fail("entries", f'The stage "{stage.name}" is switched off.')
        ordered.append(stage)
    return ordered


def _write_items(template: StageTemplate, entries: list[str], stages: list[PipelineStage]) -> None:
    by_key = {f"{CUSTOM_PREFIX}{s.pk}": s for s in stages}
    template.items.all().delete()
    StageTemplateItem.objects.bulk_create(
        [
            StageTemplateItem(template=template, stage=by_key[key], position=index)
            for index, key in enumerate(entries)
            if key in by_key
        ]
    )


def refuse_if_stranded(company) -> None:
    """After a change (inside the transaction): every job with open applications in custom stages
    must still have those stages in its pipeline."""
    occupied = occupied_by_open(company)
    if not occupied:
        return
    names = {
        f"{CUSTOM_PREFIX}{pk}": name
        for pk, name in company_stages(company).values_list("pk", "name")
    }
    jobs = {
        j.pk: j
        for j in JobPost.objects.filter(pk__in=list(occupied)).select_related(
            "company", "stage_template"
        )
    }
    for job_id, stages in occupied.items():
        job = jobs.get(job_id)
        if job is None:
            continue
        allowed = custom_keys_allowed(job)
        for key, count in stages.items():
            if key not in allowed:
                plural = count != 1
                raise StateNotAllowed(
                    f'{count} open application{"s" if plural else ""} on "{job.title}" '
                    f'{"are" if plural else "is"} in "{names.get(key, "a custom stage")}", '
                    "which that pipeline would no longer have. Move "
                    f"{'them' if plural else 'it'} to another stage first."
                )


def _payload(template: StageTemplate) -> dict:
    return {
        "name": template.name,
        "is_default": template.is_default,
        "entries": entries_of(template),
    }


def _event(ctx, name: str, template: StageTemplate, payload: dict, request) -> None:
    record_event(
        event_type=f"stages.template.{name}",
        actor=ctx.actor,
        company=ctx.company,
        subject=template,
        payload=payload,
        request=request,
        source=ctx.source,
    )


def _lock_company_templates(ctx) -> list[StageTemplate]:
    return list(
        StageTemplate.objects.select_for_update().filter(company=ctx.company).order_by("pk")
    )


def add_stage_to_default(ctx, stage: PipelineStage, *, request=None) -> bool:
    """Append a newly created stage to the company's default template, so it can be used at once
    (U23 review L2). Returns False (and changes nothing) when there is no default template or it
    already holds the most custom stages a template may have. Call inside ``atomic()``."""
    default = next((t for t in _lock_company_templates(ctx) if t.is_default), None)
    if default is None:
        return False
    before = _payload(default)
    entries = before["entries"]
    if sum(1 for e in entries if e.startswith(CUSTOM_PREFIX)) >= MAX_CUSTOM_PER_TEMPLATE:
        return False
    StageTemplateItem.objects.create(template=default, stage=stage, position=len(entries))
    default.updated_by = ctx.actor
    default.save(update_fields=["updated_by", "updated_at"])
    default = StageTemplate.objects.get(pk=default.pk)
    _event(ctx, "updated", default, {"before": before, "after": _payload(default)}, request)
    return True


def _duplicate() -> Conflict:
    return Conflict(
        "A template with this name already exists.",
        code="CONFLICT",
        field_errors={"name": ["A template with this name already exists."]},
    )


def create_template(ctx, data: dict, *, request=None) -> StageTemplate:
    name = _clean_name(data.get("name"))
    entries = data.get("entries")
    with transaction.atomic():
        existing = _lock_company_templates(ctx)
        stages = validate_entries(ctx.company, entries)
        if any(t.name.lower() == name.lower() for t in existing):
            raise _duplicate()
        make_default = bool(data.get("is_default")) or not existing  # the first one is the default
        if make_default:
            company_templates(ctx.company).filter(is_default=True).update(is_default=False)
        try:
            with transaction.atomic():
                template = StageTemplate.objects.create(
                    company=ctx.company,
                    name=name,
                    is_default=make_default,
                    created_by=ctx.actor,
                    updated_by=ctx.actor,
                )
        except IntegrityError:
            raise _duplicate() from None
        _write_items(template, entries, stages)
        refuse_if_stranded(ctx.company)
        _event(ctx, "created", template, {"after": _payload(template)}, request)
    return template


def update_template(ctx, template_id, data: dict, *, expected_updated_at=None, request=None):
    with transaction.atomic():
        existing = _lock_company_templates(ctx)
        template = next((t for t in existing if str(t.pk) == str(template_id)), None)
        if template is None:
            raise NotFound("We could not find that stage template.")
        check_unchanged(template, expected_updated_at)
        before = _payload(template)
        if "name" in data:
            name = _clean_name(data["name"])
            if any(t.pk != template.pk and t.name.lower() == name.lower() for t in existing):
                raise _duplicate()
            template.name = name
        if "entries" in data:
            current = frozenset(k for k in entries_of(template) if k.startswith(CUSTOM_PREFIX))
            stages = validate_entries(ctx.company, data["entries"], keep_inactive=current)
            _write_items(template, data["entries"], stages)
        if "is_default" in data:
            wanted = bool(data["is_default"])
            if wanted and not template.is_default:
                company_templates(ctx.company).filter(is_default=True).update(is_default=False)
                template.is_default = True
            elif not wanted and template.is_default:
                raise StateNotAllowed(
                    "A company always has one default template. "
                    "Make another template the default instead."
                )
        template.updated_by = ctx.actor
        try:
            with transaction.atomic():
                template.save()
        except IntegrityError:
            raise _duplicate() from None
        template = StageTemplate.objects.get(pk=template.pk)
        after = _payload(template)
        refuse_if_stranded(ctx.company)
        if after != before:
            _event(
                ctx,
                "updated",
                template,
                {
                    "before": {k: v for k, v in before.items() if after[k] != v},
                    "after": {k: v for k, v in after.items() if before[k] != v},
                },
                request,
            )
    return template


__all__ = ["create_template", "refuse_if_stranded", "update_template", "validate_entries"]


STANDARD_TEMPLATE_NAME = "Standard pipeline"
WORKMAN_TEMPLATE_NAME = "Workman onboarding pipeline"


def seed_pipeline_pair(ctx, *, request=None) -> list[tuple[StageTemplate, bool]]:
    """Backend only (``manage.py seed_pipeline_templates``): two pipeline templates a job can choose
    between, "Standard pipeline" (ends at Hired) and "Workman onboarding pipeline" (the same, plus
    the stub step after Hired). Core stages only, so removing the demo data never trips over them;
    HR may add custom stages from the screen and the Workman flag stays on. Neither becomes the
    default unless the company has no template yet (then Standard does).

    Idempotent: a template of either name (any capitals) is reused, and the Workman one is switched
    on. Returns ``[(standard, created), (workman, created)]``."""
    with transaction.atomic():
        return [
            _seed_one(ctx, STANDARD_TEMPLATE_NAME, workman=False, request=request),
            _seed_one(ctx, WORKMAN_TEMPLATE_NAME, workman=True, request=request),
        ]


def _seed_one(ctx, name: str, *, workman: bool, request) -> tuple[StageTemplate, bool]:
    found = company_templates(ctx.company).select_for_update().filter(name__iexact=name).first()
    created = found is None
    if created:
        found = create_template(ctx, {"name": name, "entries": list(CORE_ORDER)}, request=request)
    if workman and not found.workman_onboarding:
        found.workman_onboarding = True
        found.updated_by = ctx.actor
        found.save(update_fields=["workman_onboarding", "updated_by", "updated_at"])
        _event(ctx, "updated", found, {"after": {"workman_onboarding": True}}, request)
    return found, created
