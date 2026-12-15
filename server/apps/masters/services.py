"""Create, edit, deactivate and activate master rows, and seed employment types.

Everything that changes a master goes through here (the API, the Excel import and the seed
command), so the same rules and the same event apply to all three.
"""

from __future__ import annotations

import re
import uuid

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.masters.kinds import CODE_PATTERN, DEFAULT_EMPLOYMENT_TYPES, ExtraField, Kind
from apps.masters.models import EmploymentType
from core.base_models import check_unchanged, diff_changed, snapshot
from core.errors import NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

REASON_MIN, REASON_MAX = 3, 500


class DuplicateMaster(ValidationFailed):
    """The row already exists (same code or same name). Imports turn this into a skipped row."""


def _tidy(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _snapshot(kind: Kind, obj) -> dict:
    fields = [kind.label_field, "status"]
    if kind.has_code:
        fields.append("code")
    fields += [f.name for f in kind.extra_fields]
    return snapshot(obj, fields)


def _clean_extra(f: ExtraField, raw) -> tuple[object | None, str | None]:
    """``(value, error)`` for one extra field."""
    if f.type == "int":
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return (None, "This is required.") if f.required else (0, None)
        try:
            number = int(str(raw).strip())
        except ValueError:
            return None, "Enter a whole number."
        if not f.min_value <= number <= f.max_value:
            return None, f"Use a number from {f.min_value} to {f.max_value}."
        return number, None
    text = _tidy(raw)
    if not text:
        return ("", "This is required.") if f.required else ("", None)
    if len(text) > f.max_length:
        return None, f"Use {f.max_length} characters or fewer."
    if f.type == "choice" and text not in f.choice_values:
        return None, "Choose one of the listed values."
    return text, None


def clean_values(kind: Kind, data: dict, *, partial: bool = False) -> dict:
    """Label, code and extra fields of a row, tidied and checked; ``partial`` skips unsent keys."""
    errors: dict[str, list[str]] = {}
    values: dict[str, object] = {}
    label = kind.label_field
    if not partial or label in data:
        text = _tidy(data.get(label))
        if not text:
            errors[label] = ["This is required."]
        elif len(text) > kind.label_max:
            errors[label] = [f"Use {kind.label_max} characters or fewer."]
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
    for f in kind.extra_fields:
        if partial and f.name not in data:
            continue
        value, error = _clean_extra(f, data.get(f.name))
        if error:
            errors[f.name] = [error]
        else:
            values[f.name] = value
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return values


def _check_duplicates(kind: Kind, company, values: dict, *, exclude_pk=None) -> None:
    """``values`` must hold the label, the code (when the kind has one) and the scope fields as
    they will be saved (on an edit: the row's own values overlaid with the changes)."""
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
        scoped = qs.filter(**{f: values[f] for f in kind.scope_fields if f in values})
        hit = (
            scoped.filter(**{f"{label}__iexact": values[label]}).first()
            if label in values
            else None
        )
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
        effective = {kind.label_field: getattr(obj, kind.label_field)}
        effective.update({f: getattr(obj, f) for f in kind.scope_fields})
        if kind.has_code:
            effective["code"] = obj.code
        effective.update(values)
        _check_duplicates(kind, ctx.company, effective, exclude_pk=obj.pk)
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


# --- ordered child rows (the items of an answer list) ---------------------------------------


def _item_errors(kind: Kind, items) -> list[dict]:
    """Checked ``[{"id": str | None, "label": str}]``; raises one error listing every problem."""
    spec = kind.children
    problems: list[str] = []
    if not isinstance(items, list):
        raise ValidationFailed(
            "Send the items as a list.", field_errors={"items": ["Send the items as a list."]}
        )
    if len(items) > spec.max_items:
        raise ValidationFailed(
            f"A list can have at most {spec.max_items} items.",
            field_errors={"items": [f"Use {spec.max_items} items or fewer."]},
            code="TOO_MANY_ITEMS",
        )
    cleaned: list[dict] = []
    seen_labels: dict[str, int] = {}
    seen_ids: set[str] = set()
    for index, raw in enumerate(items, start=1):
        raw = raw if isinstance(raw, dict) else {"label": raw}
        label = _tidy(raw.get("label"))
        item_id = raw.get("id")
        if item_id is not None:
            try:
                item_id = str(uuid.UUID(str(item_id)))
            except ValueError:
                problems.append(f"Item {index} has an unknown id.")
                continue
            if item_id in seen_ids:
                problems.append(f"Item {index} repeats an id.")
                continue
            seen_ids.add(item_id)
        if not label:
            problems.append(f"Item {index} is empty.")
        elif len(label) > spec.label_max:
            problems.append(f"Item {index} is too long (use {spec.label_max} characters or fewer).")
        elif label.lower() in seen_labels:
            problems.append(f"Item {index} repeats item {seen_labels[label.lower()]} ({label}).")
        else:
            seen_labels[label.lower()] = index
            cleaned.append({"id": item_id, "label": label})
    if problems:
        raise ValidationFailed(
            "Please correct the items.", field_errors={"items": problems}, code="VALIDATION_ERROR"
        )
    return cleaned


def replace_items(ctx, kind: Kind, row_id, items, *, expected_updated_at=None, request=None):
    """Replace the ordered items of one master row in one transaction.

    An item sent with its ``id`` keeps that id (renamed and/or moved); one sent without an id that
    matches an existing label (ignoring case) keeps the existing id too, so a client that only
    sends labels cannot break the stable ids forms copy from them. Items not sent are removed.
    Sending the same list again changes nothing and records nothing.
    """
    spec = kind.children
    if spec is None:
        raise NotFound("We could not find that master list.")
    cleaned = _item_errors(kind, items)
    with transaction.atomic():
        obj = _locked(kind, ctx, row_id)
        check_unchanged(obj, expected_updated_at)
        existing = {
            str(i.pk): i
            for i in spec.model.objects.select_for_update().filter(
                company=ctx.company, **{spec.fk: obj}
            )
        }
        unknown = [e["id"] for e in cleaned if e["id"] and e["id"] not in existing]
        if unknown:
            raise ValidationFailed(
                "Please correct the items.",
                field_errors={"items": ["One of the items does not belong to this list."]},
                code="VALIDATION_ERROR",
            )
        claimed = {e["id"] for e in cleaned if e["id"]}
        by_label = {i.label.lower(): k for k, i in existing.items() if k not in claimed}
        plan: list[tuple[object | None, str]] = []
        for entry in cleaned:
            key = entry["id"] or by_label.pop(entry["label"].lower(), None)
            if key is not None:
                claimed.add(key)
            plan.append((existing.get(key) if key else None, entry["label"]))
        before = [
            i.label for i in sorted(existing.values(), key=lambda i: (i.position, i.created_at))
        ]
        after = [label for _, label in plan]
        unchanged = (
            before == after
            and len(plan) == len(existing)
            and all(item is not None and item.position == pos for pos, (item, _) in enumerate(plan))
        )
        if unchanged:
            return obj, _items(spec, ctx.company, obj)
        keep = {str(item.pk) for item, _ in plan if item is not None}
        removed = [i for k, i in existing.items() if k not in keep]
        if removed:
            spec.model.objects.filter(pk__in=[i.pk for i in removed]).delete()
        renamed = [item for item, label in plan if item is not None and item.label != label]
        for item in renamed:  # step aside so two items may swap names inside one save
            spec.model.objects.filter(pk=item.pk).update(label=f"~{item.pk}")
        fresh = []
        for position, (item, label) in enumerate(plan):
            if item is None:
                fresh.append(
                    spec.model(
                        company=ctx.company, label=label, position=position,
                        created_by=ctx.actor, updated_by=ctx.actor, **{spec.fk: obj},
                    )
                )  # fmt: skip
            else:
                item.label, item.position, item.updated_by = label, position, ctx.actor
                item.save(update_fields=["label", "position", "updated_by", "updated_at"])
        try:
            with transaction.atomic():
                spec.model.objects.bulk_create(fresh)
        except IntegrityError:  # another save added the same label between our reads
            raise ValidationFailed(
                "Please correct the items.",
                field_errors={"items": ["An item with that text already exists."]},
            ) from None
        obj.updated_by = ctx.actor
        obj.save(update_fields=["updated_by", "updated_at"])
        record_event(
            event_type=kind.event("items_replaced"),
            actor=ctx.actor,
            company=ctx.company,
            subject=obj,
            payload={
                "before": {"items": before},
                "after": {"items": after},
                "added": len(fresh),
                "removed": len(removed),
            },
            request=request,
            source=ctx.source,
        )
    return obj, _items(spec, ctx.company, obj)


def _items(spec, company, obj) -> list:
    return list(spec.model.objects.filter(company=company, **{spec.fk: obj}).order_by("position"))


def get_items(kind: Kind, company, row_id):
    from apps.masters.selectors import get_row

    obj = get_row(kind, company, row_id)
    return obj, _items(kind.children, company, obj)


# --- skills: add several at once (the "Add all" of the not-in-the-list panel) ------------------

BULK_SKILLS_MAX = 100


def bulk_add_skills(ctx, names, *, request=None) -> dict:
    """Add skills by name. A name that matches an active skill (any case) is skipped; one that
    matches an inactive skill is switched back on; the rest are created. Per-name outcome:
    ``created``, ``reactivated``, ``exists`` or ``invalid``."""
    from apps.masters.kinds import KINDS

    kind = KINDS["skills"]
    if not isinstance(names, list) or not names:
        raise ValidationFailed("Send at least one name.", field_errors={"names": ["Required."]})
    if len(names) > BULK_SKILLS_MAX:
        raise ValidationFailed(
            f"Add at most {BULK_SKILLS_MAX} skills at a time.",
            field_errors={"names": [f"Use {BULK_SKILLS_MAX} names or fewer."]},
            code="TOO_MANY_ROWS",
        )
    results: list[dict] = []
    seen: set[str] = set()
    for raw in names:
        name = _tidy(raw) if isinstance(raw, str) else ""
        key = name.lower()
        if not name or len(name) > kind.label_max:
            results.append({"name": name[:80], "outcome": "invalid", "id": None})
            continue
        if key in seen:
            results.append({"name": name, "outcome": "exists", "id": None})
            continue
        seen.add(key)
        with transaction.atomic():
            row = kind.model.objects.filter(company=ctx.company, name__iexact=name).first()
            if row is None:
                try:
                    row = create(ctx, kind, {"name": name}, request=request)
                    outcome = "created"
                except DuplicateMaster:  # created by someone else a moment ago
                    results.append({"name": name, "outcome": "exists", "id": None})
                    continue
            elif row.status == "inactive":
                row = activate(ctx, kind, row.pk, request=request)
                outcome = "reactivated"
            else:
                outcome = "exists"
        results.append({"name": row.name, "outcome": outcome, "id": str(row.pk)})
    counts = {o: sum(1 for r in results if r["outcome"] == o) for o in
              ("created", "reactivated", "exists", "invalid")}  # fmt: skip
    if counts["created"] or counts["reactivated"]:  # a repeat that changes nothing leaves no trail
        record_event(
            event_type=kind.event("bulk_added"),
            actor=ctx.actor,
            company=ctx.company,
            payload={"requested": len(names), **counts},
            request=request,
            source=ctx.source,
        )
    return {**counts, "results": results}
