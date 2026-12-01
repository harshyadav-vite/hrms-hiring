"""Excel import for the four masters (CONTRACTS section 4.18, AS-15). Inserts only.

Natural key: department = code; the others = name (label), compared ignoring case. A row that
already exists, in the file or in the database, is skipped (`SKIPPED_DUPLICATE`), never updated.
Rows are created through ``services.create`` so the same rules and event apply as in the API.
"""

from __future__ import annotations

from apps.masters import services
from apps.masters.kinds import KINDS, Kind
from core.importer import DuplicateRow, ImportColumn, ImportSpec


def _text(row: dict, key: str) -> str:
    return str(row.get(key) or "").strip()


def _key_for(kind: Kind):
    if kind.slug == "departments":
        return lambda row, ctx: (_text(row, "code").upper(),)
    return lambda row, ctx: (" ".join(_text(row, kind.label_field).split()).lower(),)


def _exists_for(kind: Kind):
    def exists(key: tuple, ctx) -> bool:
        qs = kind.model.objects.filter(company=ctx.company)
        if kind.slug == "departments":
            return qs.filter(code=key[0]).exists()
        return qs.filter(**{f"{kind.label_field}__iexact": key[0]}).exists()

    return exists


def _commit_for(kind: Kind):
    def commit_row(row: dict, ctx, batch):
        data = {kind.label_field: row.get(kind.label_field)}
        if kind.has_code:
            data["code"] = row.get("code")
        try:
            return services.create(ctx, kind, data, import_batch_id=batch.id)
        except services.DuplicateMaster as exc:
            # The natural key clashing is a skip; a clash on the other field (a location code
            # already used by another name) is a real error the user must see.
            natural = "code" if kind.slug == "departments" else kind.label_field
            if set(exc.field_errors or {}) == {natural}:
                raise DuplicateRow from exc
            raise

    return commit_row


def _spec(kind: Kind, columns: list[ImportColumn]) -> ImportSpec:
    return ImportSpec(
        entity=kind.slug,
        scope="company",
        permission="masters.manage",
        columns=columns,
        natural_key=_key_for(kind),
        exists=_exists_for(kind),
        commit_row=_commit_for(kind),
    )


IMPORTS: list[ImportSpec] = [
    _spec(
        KINDS["departments"],
        [
            ImportColumn("name", "Name", "text", required=True, example="Audit"),
            ImportColumn(
                "code",
                "Code",
                "text",
                required=True,
                help="2-16 letters or digits, starting with a letter; used in application numbers",
                example="AUD",
            ),
        ],
    ),
    _spec(
        KINDS["locations"],
        [
            ImportColumn("name", "Name", "text", required=True, example="New Delhi"),
            ImportColumn(
                "code",
                "Code",
                "text",
                help="Optional. 2 to 16 letters or digits, starting with a letter.",
                example="DEL",
            ),
        ],
    ),
    _spec(
        KINDS["employment-types"],
        [ImportColumn("name", "Name", "text", required=True, example="Full-time")],
    ),
    _spec(
        KINDS["rejection-reasons"],
        [ImportColumn("label", "Label", "text", required=True, example="Skills do not match")],
    ),
]
