"""Internal notes (append-only, never public) and company tags (U16)."""

from __future__ import annotations

from django.db import IntegrityError, connection, transaction
from django.db.models import QuerySet, Value
from django.db.models.functions import Lower

from apps.applications.models import ApplicationTag, Note, Tag
from apps.applications.scoping import get_application_for
from core.errors import StateNotAllowed, ValidationFailed
from core.events import record_event

MAX_NOTE = 5000
MAX_TAG = 60


def add_note(ctx, application_id, body: str, *, request=None) -> Note:
    """Notes are append-only: there is no edit and no delete. Panel members may add notes on their
    panel job's applications (``applications.notes`` is a panel-also key)."""
    text = (body or "").strip()
    if not text:
        raise ValidationFailed("Write the note.", field_errors={"body": ["Write the note."]})
    if len(text) > MAX_NOTE:
        raise ValidationFailed(
            f"A note can be at most {MAX_NOTE} characters.",
            field_errors={"body": [f"At most {MAX_NOTE} characters."]},
        )
    with transaction.atomic():
        application = get_application_for(ctx, application_id, need="applications.notes")
        note = Note.objects.create(
            application=application, body=text, author=ctx.actor, created_by=ctx.actor
        )
        record_event(  # the text is never put in the log
            event_type="applications.note.added",
            actor=ctx.actor,
            company=ctx.company,
            subject=application,
            request=request,
            source=ctx.source,
            payload={"noteId": str(note.pk)},
        )
    return note


def clean_tag_name(raw: str) -> str:
    name = " ".join((raw or "").split())
    if not name:
        raise ValidationFailed("Enter a tag.", field_errors={"name": ["Enter a tag."]})
    if len(name) > MAX_TAG:
        raise ValidationFailed(
            f"A tag can be at most {MAX_TAG} characters.",
            field_errors={"name": [f"At most {MAX_TAG} characters."]},
        )
    return name


def _switched_off() -> ValidationFailed:
    message = "This tag is switched off."
    return ValidationFailed(message, field_errors={"name": [message]}, code="TAG_SWITCHED_OFF")


def _name_taken() -> ValidationFailed:
    message = "A tag with this name already exists."
    return ValidationFailed(message, field_errors={"name": [message]}, code="TAG_NAME_TAKEN")


def find_tags_named(company_id, name: str) -> QuerySet[Tag]:
    """Tags of the company whose lower-cased name equals ``name`` lower-cased: the same test the
    database constraint ``tag_unique_name_ci`` applies (``iexact`` upper-cases and can disagree for
    a few letters such as the German sharp s)."""
    return Tag.objects.annotate(_lowered=Lower("name")).filter(
        company_id=company_id, _lowered=Lower(Value(name))
    )


def _usable(tag: Tag) -> Tag:
    """The tag to link: a merged tag stands for its target; a switched-off one is refused."""
    if tag.merged_into_id is not None:
        tag = tag.merged_into
    if tag.status != Tag.STATUS_ACTIVE:
        raise _switched_off()
    return tag


def check_tag_addable(ctx, name: str) -> None:
    """Raise the same 400 ``add_tag`` would, without creating anything (used before a bulk run)."""
    existing = (
        find_tags_named(ctx.company.pk, clean_tag_name(name)).select_related("merged_into").first()
    )
    if existing is not None:
        _usable(existing)


def _get_or_create_tag(ctx, name: str) -> Tag:
    lookup = find_tags_named(ctx.company.pk, name).select_related("merged_into")
    existing = lookup.first()
    if existing is not None:
        return _usable(existing)
    try:
        with transaction.atomic():
            return Tag.objects.create(company=ctx.company, name=name, created_by=ctx.actor)
    except IntegrityError:  # lost a race with the same name (or a letter pair iexact misses)
        existing = lookup.first()
        if existing is None:
            raise _name_taken() from None
        return _usable(existing)


class _Retry(Exception):
    """The tag we locked was merged away while we waited: resolve the name again."""


def _share_lock(tag_id) -> None:
    """``FOR SHARE`` on one tag row: adders do not queue behind each other, but wait for a merge or
    switch-off (``FOR UPDATE``) in flight. An adder holds this one row only, and a merge takes its
    rows together in id order, so the two cannot wait on each other in a cycle."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM applications_tag WHERE id = %s FOR SHARE", [tag_id])


def _lock_usable_tag(ctx, name: str) -> Tag:
    """The tag to link, share-locked and re-read after the lock. Each attempt is a savepoint, so
    a retry releases the lock it took."""
    for _ in range(3):
        try:
            with transaction.atomic():
                tag = _get_or_create_tag(ctx, name)
                _share_lock(tag.pk)
                fresh = Tag.objects.get(pk=tag.pk)
                if fresh.merged_into_id is not None:
                    raise _Retry
                if fresh.status != Tag.STATUS_ACTIVE:
                    raise _switched_off()
                return fresh
        except _Retry:
            continue
    raise StateNotAllowed("Tags are being changed. Try again in a moment.")


def add_tag(ctx, application_id, name: str, *, request=None) -> Tag:
    """Tag an application. Repeating it is a no-op (no second row, no second event). A name that
    matches a switched-off tag is refused (400); one that matches a merged tag uses its target."""
    clean = clean_tag_name(name)
    with transaction.atomic():
        application = get_application_for(ctx, application_id, need="applications.tags")
        # Locked and re-checked: a merge or switch-off in flight finishes first, so nothing is
        # linked to a tag that was just merged away or switched off.
        tag = _lock_usable_tag(ctx, clean)
        _, created = ApplicationTag.objects.get_or_create(
            application=application, tag=tag, defaults={"created_by": ctx.actor}
        )
        if created:
            record_event(
                event_type="applications.tag.added",
                actor=ctx.actor,
                company=ctx.company,
                subject=application,
                request=request,
                source=ctx.source,
                payload={"tag": tag.name, "tagId": str(tag.pk)},
            )
    return tag


def remove_tag(ctx, application_id, tag_id, *, request=None) -> None:
    with transaction.atomic():
        application = get_application_for(ctx, application_id, need="applications.tags")
        links = ApplicationTag.objects.filter(
            application=application, tag_id=tag_id, tag__company_id=ctx.company.pk
        ).select_related("tag")
        for link in links:
            name = link.tag.name
            link.delete()
            record_event(
                event_type="applications.tag.removed",
                actor=ctx.actor,
                company=ctx.company,
                subject=application,
                request=request,
                source=ctx.source,
                payload={"tag": name, "tagId": str(tag_id)},
            )
