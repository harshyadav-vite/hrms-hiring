"""Create, edit, deactivate and activate master rows, and seed employment types.

Everything that changes a master goes through here (the API, the Excel import and the seed
command), so the same rules and the same event apply to all three.
"""

from __future__ import annotations

import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.masters.kinds import CODE_PATTERN, DEFAULT_EMPLOYMENT_TYPES, Kind
from apps.masters.models import EmploymentType
from core.base_models import check_unchanged, diff_changed, snapshot
from core.errors import NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

LABEL_MAX = {"departments": 120, "locations": 120, "employment-types": 80, "rejection-reasons": 200}
REASON_MIN, REASON_MAX = 3, 500


class DuplicateMaster(ValidationFailed):
    """The row already exists (same code or same name). Imports turn this into a skipped row."""


def _tidy(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _snapshot(kind: Kind, obj) -> dict:
    fields = [kind.label_field, "status"]
    if kind.has_code:
        fields.append("code")
    return snapshot(obj, fields)


def clean_values(kind: Kind, data: dict, *, partial: bool = False) -> dict:
    """The label and code of a row, tidied and checked. ``partial`` skips keys not sent."""
    errors: dict[str, list[str]] = {}
    values: dict[str, str] = {}
    label = kind.label_field
    if not partial or label in data:
        text = _tidy(data.get(label))
        if not text:
            errors[label] = ["This is required."]
        elif len(text) > LABEL_MAX[kind.slug]:
            errors[label] = [f"Use {LABEL_MAX[kind.slug]} characters or fewer."]
        else:
            values[label] = text
    if kind.has_code and (not partial or "code" in data):
        code = _tidy(data.get("code")).upper()
        if not code:
            if kind.code_required:
                errors["code"] = ["This is required."]
            else:
                values["code"] = ""
        elif not CODE_PATTERN.match(code):
            errors["code"] = [
                "Use 2 to 16 letters or digits, starting with a letter (for example AUD)."
            ]
        else:
            values["code"] = code
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return values


def _check_duplicates(kind: Kind, company, values: dict, *, exclude_pk=None) -> None:
    qs = kind.model.objects.filter(company=company)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    label = kind.label_field
    errors: dict[str, list[str]] = {}

    def note(field: str, what: str, row) -> None:
        state = " (inactive)" if row.status == "inactive" else ""
        errors[field] = [f"A {kind.singular_title} with this {what} already exists{state}."]

    if kind.slug == "departments":
        hit = qs.filter(code=values["code"]).first() if "code" in values else None
        if hit:
            note("code", "code", hit)
    else:
        hit = qs.filter(**{f"{label}__iexact": values[label]}).first() if label in values else None
        if hit:
            note(label, "name" if label == "name" else "text", hit)
        if kind.has_code and values.get("code"):
            hit = qs.filter(code=values["code"]).first()
            if hit:
                note("code", "code", hit)
    if errors:
        raise DuplicateMaster("That already exists.", field_errors=errors)


def _race_error(kind: Kind) -> DuplicateMaster:
    field = "code" if kind.slug == "departments" else kind.label_field
    return DuplicateMaster(
        "That already exists.",
        field_errors={field: [f"A {kind.singular_title} with this value already exists."]},
    )


def create(ctx, kind: Kind, data: dict, *, request=None, import_batch_id=None):
    values = clean_values(kind, data)
    with transaction.atomic():
        _check_duplicates(kind, ctx.company, values)
        try:
            with transaction.atomic():
                obj = kind.model.objects.create(
                    company=ctx.company, created_by=ctx.actor, updated_by=ctx.actor, **values
                )
        except IntegrityError:  # two people saving the same thing at once
            raise _race_error(kind) from None
        payload = {"after": _snapshot(kind, obj)}
        if import_batch_id:
            payload["import_batch_id"] = str(import_batch_id)
        record_event(
            event_type=kind.event("created"),
            actor=ctx.actor,
            company=ctx.company,
            subject=obj,
            payload=payload,
            request=request,
            source=ctx.source,
        )
    return obj


def _locked(kind: Kind, ctx, row_id):
    obj = kind.model.objects.select_for_update().filter(company=ctx.company, pk=row_id).first()
    if obj is None:
        raise NotFound("We could not find that record.")
    return obj


def update(ctx, kind: Kind, row_id, data: dict, *, expected_updated_at=None, request=None):
    values = clean_values(kind, data, partial=True)
    with transaction.atomic():
        obj = _locked(kind, ctx, row_id)
        check_unchanged(obj, expected_updated_at)
        before = _snapshot(kind, obj)
        if kind.has_code and obj.code and values.get("code", obj.code) != obj.code:
            # A code may be set once: department codes are inside issued application numbers.
            raise ValidationFailed(
                "The code cannot be changed once it is set.",
                field_errors={"code": ["The code cannot be changed once it is set."]},
                code="CODE_IMMUTABLE",
            )
        _check_duplicates(kind, ctx.company, values, exclude_pk=obj.pk)
        for key, value in values.items():
            setattr(obj, key, value)
        obj.updated_by = ctx.actor
        try:
            with transaction.atomic():
                obj.save()
        except IntegrityError:
            raise _race_error(kind) from None
        changes = diff_changed(before, _snapshot(kind, obj))
        if changes["after"]:
            record_event(
                event_type=kind.event("updated"),
                actor=ctx.actor,
                company=ctx.company,
                subject=obj,
                payload=changes,
                request=request,
                source=ctx.source,
            )
    return obj


def clean_reason(reason) -> str:
    text = _tidy(reason)
    if len(text) < REASON_MIN:
        raise ValidationFailed(
            "Give a reason of at least 3 characters.",
            field_errors={"reason": [f"Give a reason of at least {REASON_MIN} characters."]},
        )
    if len(text) > REASON_MAX:
        raise ValidationFailed(
            "That reason is too long.",
            field_errors={"reason": [f"Use {REASON_MAX} characters or fewer."]},
        )
    return text


def deactivate(ctx, kind: Kind, row_id, reason: str, *, request=None):
    """Soft switch off. A row still used by requisitions or jobs may be deactivated: those
    records keep pointing at it, it only stops being offered in pickers."""
    reason = clean_reason(reason)
    with transaction.atomic():
        obj = _locked(kind, ctx, row_id)
        if obj.status == "inactive":
            raise StateNotAllowed(f"This {kind.singular_title} is already inactive.")
        before = _snapshot(kind, obj)
        obj.status = "inactive"
        obj.deactivated_at = timezone.now()
        obj.deactivated_by = ctx.actor
        obj.deactivation_reason = reason
        obj.updated_by = ctx.actor
        obj.save()
        payload = diff_changed(before, _snapshot(kind, obj))
        payload["reason"] = reason
        record_event(
            event_type=kind.event("deactivated"),
            actor=ctx.actor,
            company=ctx.company,
            subject=obj,
            payload=payload,
            request=request,
            source=ctx.source,
        )
    return obj


def activate(ctx, kind: Kind, row_id, *, request=None):
    with transaction.atomic():
        obj = _locked(kind, ctx, row_id)
        if obj.status == "active":
            raise StateNotAllowed(f"This {kind.singular_title} is already active.")
        before = _snapshot(kind, obj)
        obj.status = "active"
        obj.deactivated_at = None
        obj.deactivated_by = None
        obj.deactivation_reason = ""
        obj.updated_by = ctx.actor
        obj.save()
        record_event(
            event_type=kind.event("activated"),
            actor=ctx.actor,
            company=ctx.company,
            subject=obj,
            payload=diff_changed(before, _snapshot(kind, obj)),
            request=request,
            source=ctx.source,
        )
    return obj


def seed_employment_types(company) -> int:
    """The F06 list for one company. Safe to run again: existing names (any case) are left alone."""
    created = 0
    existing = {
        n.lower()
        for n in EmploymentType.objects.filter(company=company).values_list("name", flat=True)
    }
    for name in DEFAULT_EMPLOYMENT_TYPES:
        if name.lower() in existing:
            continue
        with transaction.atomic():
            obj, made = EmploymentType.objects.get_or_create(company=company, name=name)
            if made:
                created += 1
                record_event(
                    event_type="masters.employment_type.created",
                    company=company,
                    subject=obj,
                    payload={"after": {"name": name, "status": "active"}, "seeded": True},
                    source="system",
                )
    return created
