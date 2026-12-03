"""Add to and remove from the blacklist (plan "Blacklist", K01-K03, AS-10).

Everything that changes an entry goes through here (the API, the bulk action, the Excel import and
the drawer action), so one set of rules and one set of events applies to all of them.

* Only the keyed hash of the *normalised* email (K02) and E.164 phone (K03) and a masked copy are
  stored. The plain values live only in the variables of ``add_entry`` for the length of the call.
* An entry is never deleted: removal sets ``removed_*`` (terminal) and a new entry may be added
  later for the same person, so the history stays.
* Adding an entry rejects, withdraws and changes **nothing**. It only tells the HR admins of every
  company that has open applications from the person (plan "Effect", ``notify``).
* Events and notifications carry masked values only.
"""

from __future__ import annotations

import re

import structlog
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.blacklist import selectors
from apps.blacklist.models import REASONS, BlacklistEntry
from core.errors import Conflict, StateNotAllowed, ValidationFailed
from core.events import record_event
from core.masking import mask_email, mask_phone
from core.normalize import email_hash, normalize_email, normalize_phone, phone_hash

log = structlog.get_logger("hrms.blacklist")

NOTE_MAX = 2000
REASON_MIN, REASON_MAX = 3, 500
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALREADY = "Already blacklisted"


class AlreadyBlacklisted(Conflict):
    """An active entry already matches this email or phone. Imports turn it into a skipped row."""

    code = "CONFLICT"
    title = ALREADY


def _tidy(value) -> str:
    return re.sub(r"[ \t]+", " ", str(value or "")).strip()


def clean_reason_text(value) -> str:
    """The typed reason for a removal: required, 3 to 500 characters."""
    text = _tidy(value)
    if len(text) < REASON_MIN:
        raise ValidationFailed(
            "Please give a reason for removing this entry.",
            field_errors={"reason": [f"Write at least {REASON_MIN} characters."]},
        )
    if len(text) > REASON_MAX:
        raise ValidationFailed(
            "That reason is too long.",
            field_errors={"reason": [f"Use {REASON_MAX} characters or fewer."]},
        )
    return text


def _identity(email, phone) -> dict:
    """Clean and normalise the contact. Returns ``{email_hash, email_masked, phone_hash,
    phone_masked}`` (hash None when that contact is not given)."""
    errors: dict[str, list[str]] = {}
    out = {"email_hash": None, "email_masked": "", "phone_hash": None, "phone_masked": ""}
    raw_email, raw_phone = _tidy(email), _tidy(phone)
    if raw_email:
        if len(raw_email) > 254 or not _EMAIL.match(raw_email):
            errors["email"] = ["Enter a valid email address."]
        else:
            try:
                normal = normalize_email(raw_email)
                out["email_hash"] = email_hash(raw_email)
                out["email_masked"] = mask_email(normal)
            except ValidationFailed as exc:
                errors["email"] = (exc.field_errors or {}).get("email") or [exc.detail]
    if raw_phone:
        try:
            normal_phone = normalize_phone(raw_phone)
            out["phone_hash"] = phone_hash(raw_phone)
            out["phone_masked"] = mask_phone(normal_phone)
        except ValidationFailed as exc:
            errors["phone"] = (exc.field_errors or {}).get("phone") or [exc.detail]
    if not errors and not (out["email_hash"] or out["phone_hash"]):
        errors["email"] = ["Enter an email address or a phone number."]
        errors["phone"] = ["Enter an email address or a phone number."]
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return out


def identity_of(email, phone) -> dict:
    """The stored form of a contact: hashes and masked copies, never the plain values. The Excel
    import keeps this (not the plain email or phone) in its batch."""
    return _identity(email, phone)


def clean_entry(*, email, phone, reason, note, identity=None) -> tuple[dict, str, str]:
    """Validate an add request. Returns (identity, reason, note) or raises ``ValidationFailed``
    with every problem at once. ``identity`` is a ready ``identity_of`` result (imports)."""
    errors: dict[str, list[str]] = {}
    ident: dict = {}
    try:
        if identity is not None:
            ident = dict(identity)
            if not (ident.get("email_hash") or ident.get("phone_hash")):
                errors["email"] = errors["phone"] = ["Enter an email address or a phone number."]
        else:
            ident = _identity(email, phone)
    except ValidationFailed as exc:
        errors.update(exc.field_errors or {})
    reason = str(reason or "").strip()
    if reason not in REASONS:
        errors["reason"] = ["Choose a reason from the list."]
    note_text = str(note or "").strip()
    if not note_text:
        errors["note"] = ["Add a short note so others know why."]
    elif len(note_text) > NOTE_MAX:
        errors["note"] = [f"Use {NOTE_MAX} characters or fewer."]
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return ident, reason, note_text


def _active_matches(ident: dict) -> list[BlacklistEntry]:
    query = Q(pk__in=[])
    if ident["email_hash"]:
        query |= Q(email_hash=ident["email_hash"])
    if ident["phone_hash"]:
        query |= Q(phone_hash=ident["phone_hash"])
    return list(BlacklistEntry.objects.filter(query, removed_at__isnull=True))


def _masked_payload(ident: dict) -> dict:
    payload: dict = {}
    if ident["email_masked"]:
        payload["email_masked"] = ident["email_masked"]
    if ident["phone_masked"]:
        payload["phone_masked"] = ident["phone_masked"]
    return payload


def _refuse_add(
    ctx, ident: dict, reason: str, *, request, field_errors: dict, defer: bool = False
) -> AlreadyBlacklisted:
    """The 409 for an add that finds the contact already blocked. Every refusal is an event. With
    ``defer`` the event is not written now but left on ``exc.record_event`` for the caller to write
    once its savepoint has rolled back (an import row), so the event is not rolled back with it."""

    def record() -> None:
        record_event(
            event_type="blacklist.entry.add_refused",
            actor=ctx.actor,
            company=ctx.company,
            request=request,
            source=ctx.source,
            payload={"why": "already_blacklisted", "reason": reason, **_masked_payload(ident)},
        )

    exc = AlreadyBlacklisted(ALREADY, field_errors=field_errors)
    exc.record_event = record  # type: ignore[attr-defined]
    if not defer:
        record()
    return exc


def add_entry(
    ctx,
    *,
    email=None,
    phone=None,
    reason: str,
    note: str,
    request=None,
    import_batch_id=None,
    skip_existing: bool = False,
    identity: dict | None = None,
    defer_refusal_event: bool = False,
) -> tuple[BlacklistEntry, dict]:
    """Block an email and/or a phone number in every company.

    Returns ``(entry, counts)`` where ``counts`` is ``{company_id: open applications}`` of the
    matched candidate(s). An active entry already matching the email or the phone refuses with 409
    ``CONFLICT`` ("Already blacklisted"), unless ``skip_existing`` is set: then the contacts that
    are already blocked are left out and only the new ones are added (still 409 if none are new).
    """
    ident, reason, note = clean_entry(
        email=email, phone=phone, reason=reason, note=note, identity=identity
    )
    existing = _active_matches(ident)
    if existing:
        taken = {e.email_hash for e in existing if e.email_hash} | {
            e.phone_hash for e in existing if e.phone_hash
        }
        blocked = {
            key: ident[f"{key}_hash"] in taken for key in ("email", "phone") if ident[f"{key}_hash"]
        }
        if skip_existing and not all(blocked.values()):
            for key, is_taken in blocked.items():
                if is_taken:
                    ident[f"{key}_hash"], ident[f"{key}_masked"] = None, ""
        else:
            errors = {key: [f"{ALREADY}."] for key, is_taken in blocked.items() if is_taken}
            raise _refuse_add(
                ctx, ident, reason, request=request, field_errors=errors, defer=defer_refusal_event
            )
    try:
        with transaction.atomic():
            entry = BlacklistEntry.objects.create(
                email_hash=ident["email_hash"],
                email_masked=ident["email_masked"],
                phone_hash=ident["phone_hash"],
                phone_masked=ident["phone_masked"],
                reason=reason,
                note=note,
                added_in_company=ctx.company,
                added_by=ctx.actor,
                created_by=ctx.actor,
                updated_by=ctx.actor,
            )
            counts = selectors.open_application_counts(entry)
            payload = {
                "reason": reason,
                "has_note": True,
                "open_applications": sum(counts.values()),
                **_masked_payload(ident),
            }
            if import_batch_id:
                payload["import_batch_id"] = str(import_batch_id)
            record_event(
                event_type="blacklist.entry.added",
                actor=ctx.actor,
                company=ctx.company,
                subject=entry,
                request=request,
                source=ctx.source,
                payload=payload,
            )
            _end_trust(entry, request)
            _notify_open_applications(entry, counts, ctx)
    except IntegrityError:  # two people adding the same contact at once
        # Say which contact lost the race: the one that is now on an active entry.
        taken = {e.email_hash for e in _active_matches(ident) if e.email_hash} | {
            e.phone_hash for e in _active_matches(ident) if e.phone_hash
        }
        errors = {
            key: [f"{ALREADY}."]
            for key in ("email", "phone")
            if ident[f"{key}_hash"] and ident[f"{key}_hash"] in taken
        } or {key: [f"{ALREADY}."] for key in ("email", "phone") if ident[f"{key}_hash"]}
        raise _refuse_add(
            ctx, ident, reason, request=request, field_errors=errors, defer=defer_refusal_event
        ) from None
    log.info("blacklist.entry.added", entry_id=str(entry.pk), open=sum(counts.values()))
    return entry, counts


def _end_trust(entry: BlacklistEntry, request) -> None:
    """The person's trusted browsers and unused codes stop working at once (U15 follow-up)."""
    if entry.email_hash:
        from apps.candidates.services.devices import forget_devices

        forget_devices(entry.email_hash, request=request)


def _notify_open_applications(entry: BlacklistEntry, counts: dict, ctx) -> None:
    """Tell the HR admins of each company that holds open applications from this person. Nothing is
    rejected or changed: the admin decides, per application."""
    if not counts:
        return
    from apps.companies.models import Company
    from apps.notifications.selectors import users_with_permission
    from apps.notifications.services.notify import notify

    who = " and ".join(v for v in (entry.email_masked, entry.phone_masked) if v)
    for company in Company.objects.filter(pk__in=list(counts)):
        n = counts[company.pk]
        recipients = users_with_permission(company.pk, "blacklist.manage")
        notify(
            company_id=company.pk,
            user_ids=recipients,
            type="blacklist.open_applications",
            title=f"{n} open application{'s' if n != 1 else ''} from a blacklisted contact",
            body=(
                f"{who} was added to the blacklist. Review the open application"
                f"{'s' if n != 1 else ''} and reject or keep each one. Nothing was changed."
            ),
            link=f"/c/{company.slug}/blacklist?entry={entry.pk}",
            actor=ctx.actor,
            dedupe_key=f"blacklist:{entry.pk}:{company.pk}",
        )


def remove_entry(ctx, entry_id, reason, *, request=None) -> BlacklistEntry:
    """Remove an entry for a typed reason. Terminal: a second removal is 409 ``STATE_NOT_ALLOWED``.
    The row stays (who, when, why); the person may be added again later as a new entry."""
    text = clean_reason_text(reason)
    with transaction.atomic():
        entry = selectors.get_entry(entry_id)
        entry = BlacklistEntry.objects.select_for_update().get(pk=entry.pk)
        refused = entry.removed_at is not None
        if not refused:
            entry.removed_at = timezone.now()
            entry.removed_by = ctx.actor
            entry.remove_reason = text
            entry.updated_by = ctx.actor
            entry.save()
            record_event(
                event_type="blacklist.entry.removed",
                actor=ctx.actor,
                company=ctx.company,
                subject=entry,
                request=request,
                source=ctx.source,
                payload={
                    "reason": text,
                    "email_masked": entry.email_masked,
                    "phone_masked": entry.phone_masked,
                },
            )
    if refused:
        record_event(
            event_type="blacklist.entry.remove_refused",
            actor=ctx.actor,
            company=ctx.company,
            subject=entry,
            request=request,
            source=ctx.source,
            payload={"why": "already_removed"},
        )
        raise StateNotAllowed("This entry was already removed.")
    log.info("blacklist.entry.removed", entry_id=str(entry.pk))
    return selectors.get_entry(entry.pk)


def add_for_application(
    ctx, application_id, *, reason: str, note: str, request=None
) -> tuple[BlacklistEntry, dict]:
    """The drawer action: block the contact(s) of one application's candidate. The server reads
    the email and phone from the candidate, so the browser never needs the plain values. Contacts
    that are already blocked are left out; if none is new the answer is 409 ``CONFLICT``."""
    from apps.applications.scoping import get_application_for

    application = get_application_for(ctx, application_id, need="applications.read")
    candidate = application.candidate
    return add_entry(
        ctx,
        email=candidate.email,
        phone=candidate.phone if candidate.phone_hash else None,
        reason=reason,
        note=note,
        request=request,
        skip_existing=True,
    )
