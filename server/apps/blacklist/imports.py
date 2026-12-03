"""Excel import for the blacklist (CONTRACTS 4.18, AS-15). Inserts only.

Columns: email, phone, reason, note. A row that matches an *active* entry by email or phone hash
(in the database, or the same pair twice in one file) is skipped, never updated. Rows go through
``services.add_entry``, so the same normalisation (K02, K03), events, notifications and
trusted-device clean-up apply as in the API.
"""

from __future__ import annotations

from django.db.models import Q

from apps.blacklist import services
from apps.blacklist.models import BlacklistEntry
from core.errors import ValidationFailed
from core.importer import DuplicateRow, ImportColumn, ImportSpec
from core.normalize import email_hash, phone_hash


def _hash(fn, value) -> str | None:
    if not value:
        return None
    try:
        return fn(value)
    except ValidationFailed:
        return None


def _key(row: dict, ctx) -> tuple:
    """Hashes of the normalised contact, so two spellings of one address are one row."""
    email = _hash(email_hash, row.get("email"))
    phone = _hash(phone_hash, row.get("phone"))
    if email is None and phone is None:  # unusable rows must not collapse into one another
        return ("row", str(row.get("email") or ""), str(row.get("phone") or ""), str(id(row)))
    return (email, phone)


def _exists(key: tuple, ctx) -> bool:
    if key[0] == "row":
        return False
    email, phone = key
    query = Q(pk__in=[])
    if email:
        query |= Q(email_hash=email)
    if phone:
        query |= Q(phone_hash=phone)
    return BlacklistEntry.objects.filter(query, removed_at__isnull=True).exists()


def _redact(values: dict) -> dict:
    """What the import batch keeps of a row: hashes and masked copies, never the plain email or
    phone (security guide section 2). A contact that cannot be read keeps its message instead."""
    kept = {"reason": values.get("reason"), "note": values.get("note")}
    try:
        ident = services.identity_of(values.get("email"), values.get("phone"))
    except ValidationFailed as exc:
        kept["problem"] = exc.detail
        kept["problemFields"] = exc.field_errors or {}
        return kept
    kept["identity"] = ident
    return kept


def _commit(row: dict, ctx, batch):
    if "identity" not in row:
        raise ValidationFailed(
            row.get("problem") or "Check this row.", field_errors=row.get("problemFields")
        )
    try:
        entry, _ = services.add_entry(
            ctx,
            identity=row["identity"],
            reason=row.get("reason"),
            note=row.get("note"),
            import_batch_id=batch.id,
            defer_refusal_event=True,
        )
    except services.AlreadyBlacklisted as exc:
        # The row's savepoint rolls back, so the refusal event is written after it (core/importer).
        raise DuplicateRow(after=exc.record_event) from exc
    return entry


IMPORTS: list[ImportSpec] = [
    ImportSpec(
        entity="blacklist",
        scope="company",
        permission="blacklist.manage",
        columns=[
            ImportColumn(
                "email",
                "Email",
                "email",
                help="Email and/or phone (one is needed). Gmail dots and +tags are ignored.",
                example="person@example.com",
            ),
            ImportColumn(
                "phone",
                "Phone",
                "phone",
                help="With the country code if it is not an Indian number.",
                example="+919876543210",
            ),
            ImportColumn(
                "reason",
                "Reason",
                "enum",
                required=True,
                choices=list(BlacklistEntry.REASON_CHOICES),
                example="Misconduct",
            ),
            ImportColumn(
                "note",
                "Note",
                "text",
                required=True,
                help="Why this person is blocked. Do not type the email or phone in the note.",
                example="Left the interview and abused staff",
            ),  # fmt: skip
        ],
        natural_key=_key,
        exists=_exists,
        commit_row=_commit,
        redact_row=_redact,
    )
]
