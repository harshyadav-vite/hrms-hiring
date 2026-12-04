"""Create, edit, deactivate and activate custom sub-stages (H01). Every change is an event with
before/after. A custom stage has a name unique in the company, the label the candidate sees
(default "Under review") and a position (display order in lists and pickers)."""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Max

from apps.applications.models import Application
from apps.stages.models import PipelineStage
from apps.stages.selectors import CUSTOM_PREFIX, company_stages, stage_key
from apps.stages.services.common import tidy
from core.base_models import check_unchanged, diff_changed, snapshot
from core.errors import Conflict, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

NAME_MAX = 120
LABEL_MAX = 60
FIELDS = ["name", "candidate_label", "position", "active"]


def _fail(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(
        "Please correct the highlighted fields.", field_errors={field: [message]}
    )


def _clean_name(value) -> str:
    name = tidy(value)
    if not name:
        raise _fail("name", "Enter a name for the stage.")
    if len(name) > NAME_MAX:
        raise _fail("name", f"Use {NAME_MAX} characters or fewer.")
    return name


def _clean_label(value) -> str:
    label = tidy(value)
    if not label:
        raise _fail("candidate_label", "Enter what the candidate should see for this stage.")
    if len(label) > LABEL_MAX:
        raise _fail("candidate_label", f"Use {LABEL_MAX} characters or fewer.")
    return label


def _clean_position(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 1000:
        raise _fail("position", "Use a whole number from 0 to 1000.")
    return value


def _duplicate(name: str) -> Conflict:
    return Conflict(
        "A stage with this name already exists.",
        code="CONFLICT",
        field_errors={"name": ["A stage with this name already exists."]},
    )


def _name_taken(company, name: str, *, exclude_pk=None) -> bool:
    qs = company_stages(company).filter(name__iexact=name)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


def _lock(ctx, stage_id) -> PipelineStage:
    found = (
        PipelineStage.objects.select_for_update().filter(company=ctx.company, pk=stage_id).first()
    )
    if found is None:
        raise NotFound("We could not find that stage.")
    return found


def _event(ctx, name: str, stage: PipelineStage, payload: dict, request) -> None:
    record_event(
        event_type=f"stages.stage.{name}",
        actor=ctx.actor,
        company=ctx.company,
        subject=stage,
        payload=payload,
        request=request,
        source=ctx.source,
    )


def create_stage(ctx, data: dict, *, request=None) -> PipelineStage:
    name = _clean_name(data.get("name"))
    label = _clean_label(data["candidate_label"]) if "candidate_label" in data else "Under review"
    with transaction.atomic():
        if _name_taken(ctx.company, name):
            raise _duplicate(name)
        if "position" in data and data["position"] is not None:
            position = _clean_position(data["position"])
        else:
            top = company_stages(ctx.company).aggregate(top=Max("position"))["top"]
            position = 0 if top is None else top + 1
        try:
            with transaction.atomic():
                stage = PipelineStage.objects.create(
                    company=ctx.company,
                    name=name,
                    candidate_label=label,
                    position=position,
                    created_by=ctx.actor,
                    updated_by=ctx.actor,
                )
        except IntegrityError:  # two people saving the same name at once
            raise _duplicate(name) from None
        # Usable at once: the default template gets it (L2). Without a default template the
        # screen tells the HR admin to add the stage to one.
        from apps.stages.services.templates import add_stage_to_default

        added = add_stage_to_default(ctx, stage, request=request)
        _event(
            ctx,
            "created",
            stage,
            {"after": snapshot(stage, FIELDS), "added_to_default_template": added},
            request,
        )
    return stage


def update_stage(ctx, stage_id, data: dict, *, expected_updated_at=None, request=None):
    with transaction.atomic():
        stage = _lock(ctx, stage_id)
        check_unchanged(stage, expected_updated_at)
        before = snapshot(stage, FIELDS)
        if "name" in data:
            name = _clean_name(data["name"])
            if _name_taken(ctx.company, name, exclude_pk=stage.pk):
                raise _duplicate(name)
            stage.name = name
        if "candidate_label" in data:
            stage.candidate_label = _clean_label(data["candidate_label"])
        if "position" in data:
            stage.position = _clean_position(data["position"])
        stage.updated_by = ctx.actor
        try:
            with transaction.atomic():
                stage.save()
        except IntegrityError:
            raise _duplicate(stage.name) from None
        change = diff_changed(before, snapshot(stage, FIELDS))
        if change["after"]:
            _event(ctx, "updated", stage, change, request)
    return stage


def deactivate_stage(ctx, stage_id, *, request=None) -> PipelineStage:
    """Switch the stage off. Refused (409 ``STATE_NOT_ALLOWED``) when it is already off or while
    open applications sit in it (move them first)."""
    with transaction.atomic():
        stage = _lock(ctx, stage_id)
        if not stage.active:
            raise StateNotAllowed("This stage is already switched off.")
        open_here = Application.objects.filter(
            company=ctx.company, is_open=True, stage=stage_key(stage)
        ).count()
        if open_here:
            raise StateNotAllowed(
                f"{open_here} open application{'s' if open_here != 1 else ''} "
                f"{'is' if open_here == 1 else 'are'} in this stage. "
                "Move them to another stage before switching it off."
            )
        stage.active = False
        stage.updated_by = ctx.actor
        stage.save(update_fields=["active", "updated_by", "updated_at"])
        _event(
            ctx,
            "deactivated",
            stage,
            {"before": {"active": True}, "after": {"active": False}},
            request,
        )
    return stage


def activate_stage(ctx, stage_id, *, request=None) -> PipelineStage:
    with transaction.atomic():
        stage = _lock(ctx, stage_id)
        if stage.active:
            raise StateNotAllowed("This stage is already switched on.")
        stage.active = True
        stage.updated_by = ctx.actor
        stage.save(update_fields=["active", "updated_by", "updated_at"])
        _event(
            ctx,
            "activated",
            stage,
            {"before": {"active": False}, "after": {"active": True}},
            request,
        )
    return stage


__all__ = [
    "CUSTOM_PREFIX",
    "activate_stage",
    "create_stage",
    "deactivate_stage",
    "update_stage",
]
