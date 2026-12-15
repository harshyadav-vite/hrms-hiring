"""Applicant tags admin (U56): rename, merge, switch off and on.

All of it needs ``applications.tags.manage`` (HR admin, technical admin). Rows are found by
``(company, id)`` only, so another company's tag is a 404, and every change runs in one transaction
under ``select_for_update`` (merge locks both tags in id order so two opposite merges cannot
deadlock). Nothing is deleted: a merged tag stays as an inactive row with ``merged_into`` set and
its name stays reserved, so typing it again resolves to the target.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.applications.models import ApplicationTag, Tag
from apps.applications.services.notes import clean_tag_name, find_tags_named
from core.errors import Forbidden, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

MANAGE_KEY = "applications.tags.manage"
REASON_MIN = 3
REASON_MAX = 500


def _need_manage(ctx) -> None:
    if not ctx.has(MANAGE_KEY):
        raise Forbidden("You do not have permission to manage tags.")


def _locked(ctx, tag_id) -> Tag:
    tag = Tag.objects.select_for_update().filter(company_id=ctx.company.pk, pk=tag_id).first()
    if tag is None:
        raise NotFound("We could not find that tag.")
    return tag


def _snapshot(tag: Tag) -> dict:
    return {
        "name": tag.name,
        "status": tag.status,
        "mergedInto": str(tag.merged_into_id) if tag.merged_into_id else None,
    }


def _taken() -> ValidationFailed:
    message = "A tag with this name already exists."
    return ValidationFailed(message, field_errors={"name": [message]}, code="TAG_NAME_TAKEN")


def rename(ctx, tag_id, name: str, *, request=None) -> Tag:
    """Change the name (case-insensitively unique per company, 60 characters). Linked
    applications keep the same tag, so they show the new name. Repeating it is a no-op."""
    _need_manage(ctx)
    clean = clean_tag_name(name)
    with transaction.atomic():
        tag = _locked(ctx, tag_id)
        if tag.name == clean:
            return tag
        clash = find_tags_named(ctx.company.pk, clean).exclude(pk=tag.pk).exists()
        if clash:
            raise _taken()
        before = _snapshot(tag)
        tag.name = clean
        tag.updated_by = ctx.actor
        try:
            with transaction.atomic():
                tag.save()
        except IntegrityError:  # lost a race with the same name
            raise _taken() from None
        record_event(
            event_type="applications.tag.renamed",
            actor=ctx.actor,
            company=ctx.company,
            subject=tag,
            request=request,
            source=ctx.source,
            payload={"before": {"name": before["name"]}, "after": {"name": tag.name}},
        )
    return tag


def _lock_set(company_id, tag_id, target_id) -> dict[str, Tag]:
    """One statement, rows in id order: the source, the target and every tag merged into the source
    (they are repointed by the merge). Adders hold a single tag row (``FOR SHARE``)."""
    return {
        str(t.pk): t
        for t in Tag.objects.select_for_update()
        .filter(company_id=company_id)
        .filter(Q(pk__in=[tag_id, target_id]) | Q(merged_into_id=tag_id))
        .order_by("pk")
    }


def _lock_merge_set(company_id, tag_id, target_id) -> dict[str, Tag]:
    """Lock the set, then look again: a statement works from its own snapshot, so a tag merged
    into the source while we waited for a lock is missed by the first pass. Repeat until the set
    stops growing (the locks are kept, so a later pass only adds rows)."""
    rows = _lock_set(company_id, tag_id, target_id)
    for _ in range(5):
        again = _lock_set(company_id, tag_id, target_id)
        if set(again) == set(rows):
            return again
        rows = again
    raise StateNotAllowed("Tags are being changed. Try again in a moment.")


def merge(ctx, tag_id, target_id, *, request=None) -> Tag:
    """Merge A (``tag_id``) into B (``target_id``): A's links move to B (a link that would double
    one B already has is dropped), A becomes inactive with ``merged_into=B``. The target must be an
    active tag of the same company. Merging twice is 409."""
    _need_manage(ctx)
    if str(tag_id) == str(target_id):
        raise ValidationFailed(
            "Pick a different tag to merge into.",
            field_errors={"targetId": ["Pick a different tag to merge into."]},
            code="TAG_MERGE_SAME",
        )
    with transaction.atomic():
        rows = _lock_merge_set(ctx.company.pk, tag_id, target_id)
        source = rows.get(str(tag_id))
        if source is None:
            raise NotFound("We could not find that tag.")
        target = rows.get(str(target_id))
        if source.merged_into_id is not None:
            raise StateNotAllowed("This tag has already been merged.", code="TAG_ALREADY_MERGED")
        if target is None:  # missing, or another company's: refused the same way
            raise ValidationFailed(
                "Pick a tag from your company to merge into.",
                field_errors={"targetId": ["Pick a tag from your company to merge into."]},
                code="TAG_TARGET_INVALID",
            )
        if target.status != Tag.STATUS_ACTIVE:
            raise ValidationFailed(
                "Pick an active tag to merge into.",
                field_errors={"targetId": ["Pick an active tag to merge into."]},
                code="TAG_TARGET_INACTIVE",
            )
        before = _snapshot(source)
        have = set(
            ApplicationTag.objects.filter(tag_id=target.pk).values_list("application_id", flat=True)
        )
        moved = dropped = 0
        for link in ApplicationTag.objects.select_for_update().filter(tag_id=source.pk):
            if link.application_id in have:
                link.delete()
                dropped += 1
            else:
                link.tag_id = target.pk
                link.updated_by = ctx.actor
                link.save(update_fields=["tag", "updated_by", "updated_at"])
                have.add(link.application_id)
                moved += 1
            # So the applicant's own history explains why "Added <source>" now shows <target>.
            record_event(
                event_type="applications.tag.merged_into",
                actor=ctx.actor,
                company=ctx.company,
                subject_type="applications.application",
                subject_id=link.application_id,
                request=request,
                source=ctx.source,
                payload={"source": source.name, "target": target.name, "tagId": str(target.pk)},
            )
        # Tags merged into the source earlier now point at the new target, so a chain never forms.
        Tag.objects.filter(company_id=ctx.company.pk, merged_into_id=source.pk).update(
            merged_into_id=target.pk
        )
        if source.status == Tag.STATUS_ACTIVE:
            source.status = Tag.STATUS_INACTIVE
            source.deactivated_at = timezone.now()
            source.deactivated_by = ctx.actor
        source.deactivation_reason = f"Merged into {target.name}"
        source.merged_into = target
        source.updated_by = ctx.actor
        source.save()
        record_event(
            event_type="applications.tag.merged",
            actor=ctx.actor,
            company=ctx.company,
            subject=target,
            request=request,
            source=ctx.source,
            payload={
                "sourceId": str(source.pk),
                "source": source.name,
                "target": target.name,
                "moved": moved,
                "dropped": dropped,
                "before": before,
                "after": _snapshot(source),
            },
        )
    return source


def clean_reason(reason) -> str:
    text = " ".join(str(reason or "").split())
    if len(text) < REASON_MIN:
        raise ValidationFailed(
            f"Give a reason of at least {REASON_MIN} characters.",
            field_errors={"reason": [f"Give a reason of at least {REASON_MIN} characters."]},
        )
    if len(text) > REASON_MAX:
        raise ValidationFailed(
            "That reason is too long.",
            field_errors={"reason": [f"Use {REASON_MAX} characters or fewer."]},
        )
    return text


def deactivate(ctx, tag_id, reason: str, *, request=None) -> Tag:
    """Switch a tag off: it can no longer be added; existing links stay and can be removed."""
    _need_manage(ctx)
    text = clean_reason(reason)
    with transaction.atomic():
        tag = _locked(ctx, tag_id)
        if tag.status == Tag.STATUS_INACTIVE:
            raise StateNotAllowed("This tag is already switched off.")
        before = _snapshot(tag)
        tag.status = Tag.STATUS_INACTIVE
        tag.deactivated_at = timezone.now()
        tag.deactivated_by = ctx.actor
        tag.deactivation_reason = text
        tag.updated_by = ctx.actor
        tag.save()
        record_event(
            event_type="applications.tag.deactivated",
            actor=ctx.actor,
            company=ctx.company,
            subject=tag,
            request=request,
            source=ctx.source,
            payload={"before": before, "after": _snapshot(tag), "reason": text},
        )
    return tag


def activate(ctx, tag_id, *, request=None) -> Tag:
    """Switch a tag back on. A merged tag stays merged (its name belongs to the target)."""
    _need_manage(ctx)
    with transaction.atomic():
        tag = _locked(ctx, tag_id)
        if tag.merged_into_id is not None:
            raise StateNotAllowed(
                "A merged tag cannot be switched on again.", code="TAG_ALREADY_MERGED"
            )
        if tag.status == Tag.STATUS_ACTIVE:
            raise StateNotAllowed("This tag is already active.")
        before = _snapshot(tag)
        tag.status = Tag.STATUS_ACTIVE
        tag.deactivated_at = None
        tag.deactivated_by = None
        tag.deactivation_reason = ""
        tag.updated_by = ctx.actor
        tag.save()
        record_event(
            event_type="applications.tag.activated",
            actor=ctx.actor,
            company=ctx.company,
            subject=tag,
            request=request,
            source=ctx.source,
            payload={"before": before, "after": _snapshot(tag)},
        )
    return tag
