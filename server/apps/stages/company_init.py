"""Pipeline stages for a new company: none (the default) or a copy from another company.

Registered as the ``stages`` company initialiser. Options slice: ``{"mode": "none" | "copy",
"source": "<slug>"}``.

Copy: the source's *active* custom stages and every stage template, as the source's HR admin left
them. A template keeps its order and its default flag (only when the new company has no default
yet); a switched-off stage is left out of the copied templates, and the positions are recomputed
so the core stages keep their place. Idempotent: a stage or template whose name already exists in
the new company is skipped (a stage is reused by name when a template of a second run needs it).
"""

from __future__ import annotations

from apps.companies.services.initialise import MODE_NONE, clean_mode, source_company
from apps.stages.models import PipelineStage, StageTemplate, StageTemplateItem
from apps.stages.selectors import CUSTOM_PREFIX, entries_of, parse_custom_key
from core.events import record_event

MODES = (MODE_NONE, "copy")


def copy_stages(source, company, *, actor=None) -> dict:
    existing = {s.name.lower(): s for s in PipelineStage.objects.filter(company=company)}
    mapping: dict = {}  # source stage id -> the stage of the new company
    stages_made = stages_skipped = 0
    for stage in PipelineStage.objects.filter(company=source, active=True):  # position, name
        mine = existing.get(stage.name.lower())
        if mine is None:
            mine = PipelineStage.objects.create(
                company=company,
                name=stage.name,
                candidate_label=stage.candidate_label,
                position=stage.position,
                active=True,
                created_by=actor,
                updated_by=actor,
            )
            existing[stage.name.lower()] = mine
            stages_made += 1
        else:
            stages_skipped += 1
        mapping[stage.pk] = mine

    names = set(StageTemplate.objects.filter(company=company).values_list("name", flat=True))
    has_default = StageTemplate.objects.filter(company=company, is_default=True).exists()
    templates_made = templates_skipped = 0
    for template in StageTemplate.objects.filter(company=source).order_by("created_at", "pk"):
        if template.name in names:
            templates_skipped += 1
            continue
        entries = []
        for key in entries_of(template):
            if key.startswith(CUSTOM_PREFIX):
                pk = parse_custom_key(key)
                if pk not in mapping:  # a switched-off or unknown stage stays behind
                    continue
            entries.append(key)
        is_default = template.is_default and not has_default
        copy = StageTemplate.objects.create(
            company=company,
            name=template.name,
            is_default=is_default,
            workman_onboarding=template.workman_onboarding,
            created_by=actor,
            updated_by=actor,
        )
        StageTemplateItem.objects.bulk_create(
            [
                StageTemplateItem(template=copy, stage=mapping[parse_custom_key(key)], position=i)
                for i, key in enumerate(entries)
                if key.startswith(CUSTOM_PREFIX)
            ]
        )
        has_default = has_default or is_default
        names.add(template.name)
        templates_made += 1
    return {
        "stages_created": stages_made,
        "stages_skipped": stages_skipped,
        "templates_created": templates_made,
        "templates_skipped": templates_skipped,
    }


def initialise(company, *, options: dict, ctx, request=None) -> dict:
    mode = clean_mode(options, "stages", MODES, MODE_NONE)
    summary: dict = {"mode": mode}
    if mode == "copy":
        source = source_company(ctx, options, "stages")
        summary["source"] = source.slug
        summary.update(copy_stages(source, company, actor=ctx.actor))
        record_event(
            event_type="companies.init.stages",
            actor=ctx.actor,
            company=company,
            subject=company,
            request=request,
            source=ctx.source if request is None else None,
            payload=summary,
        )
    return summary
