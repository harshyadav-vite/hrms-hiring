"""Internal notes (append-only, never public) and company tags (U16)."""

from __future__ import annotations

from django.db import IntegrityError, transaction

from apps.applications.models import ApplicationTag, Note, Tag
from apps.applications.scoping import get_application_for
from core.errors import ValidationFailed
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
        Tag.objects.filter(company_id=ctx.company.pk, name__iexact=clean_tag_name(name))
        .select_related("merged_into")
        .first()
    )
    if existing is not None:
        _usable(existing)


def _get_or_create_tag(ctx, name: str) -> Tag:
    lookup = Tag.objects.filter(company_id=ctx.company.pk, name__iexact=name).select_related(
        "merged_into"
    )
    existing = lookup.first()
    if existing is not None:
        return _usable(existing)
    try:
        with transaction.atomic():
            return Tag.objects.create(company=ctx.company, name=name, created_by=ctx.actor)
    except IntegrityError:  # lost a race with the same name
        return _usable(lookup.get())


def add_tag(ctx, application_id, name: str, *, request=None) -> Tag:
    """Tag an application. Repeating it is a no-op (no second row, no second event). A name that
    matches a switched-off tag is refused (400); one that matches a merged tag uses its target."""
    clean = clean_tag_name(name)
    with transaction.atomic():
        application = get_application_for(ctx, application_id, need="applications.tags")
        tag = _get_or_create_tag(ctx, clean)
        # Lock the row we found: a merge or switch-off in flight finishes first, then we re-check,
        # so nothing is linked to a tag that was just merged away or switched off.
        tag = _usable(
            Tag.objects.select_for_update(of=("self",)).select_related("merged_into").get(pk=tag.pk)
        )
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
