"""Excel import for the masters (CONTRACTS section 4.18, AS-15). Inserts only.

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


def _scope_values(kind: Kind, row: dict) -> tuple:
    return tuple(_text(row, f) for f in kind.scope_fields)


def _key_for(kind: Kind):
    if kind.slug == "departments":
        return lambda row, ctx: (_text(row, "code").upper(),)
    return lambda row, ctx: (
        *_scope_values(kind, row),
        " ".join(_text(row, kind.label_field).split()).lower(),
    )


def _exists_for(kind: Kind):
    def exists(key: tuple, ctx) -> bool:
        qs = kind.model.objects.filter(company=ctx.company)
        if kind.slug == "departments":
            return qs.filter(code=key[0]).exists()
        scope = dict(zip(kind.scope_fields, key[:-1], strict=True))
        return qs.filter(**scope, **{f"{kind.label_field}__iexact": key[-1]}).exists()

    return exists


def _commit_for(kind: Kind):
    def commit_row(row: dict, ctx, batch):
        data = {kind.label_field: row.get(kind.label_field)}
        if kind.has_code:
            data["code"] = row.get("code")
        for extra in kind.extra_fields:
            data[extra.name] = row.get(extra.name)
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


_CODE_HELP = {
    "departments": "2-16 letters or digits, starting with a letter; used in application numbers",
    "locations": "Optional. 2 to 16 letters or digits, starting with a letter.",
}
_CODE_EXAMPLE = {"departments": "AUD", "locations": "DEL"}


def _columns_for(kind: Kind) -> list[ImportColumn]:
    cols = [
        ImportColumn(
            kind.label_field, kind.import_title, "text", required=True, example=kind.import_example
        )
    ]
    if kind.has_code:
        cols.append(
            ImportColumn(
                "code",
                "Code",
                "text",
                required=kind.code_required,
                help=_CODE_HELP.get(kind.slug, ""),
                example=_CODE_EXAMPLE.get(kind.slug, ""),
            )
        )
    for extra in kind.extra_fields:
        cols.append(
            ImportColumn(
                extra.name,
                extra.title,
                {"choice": "enum", "int": "number"}.get(extra.type, "text"),
                required=extra.required,
                help=extra.help,
                example=extra.example,
                choices=[(v, label) for v, label in extra.choices] if extra.choices else None,
            )
        )
    return cols


def _spec(kind: Kind) -> ImportSpec:
    return ImportSpec(
        entity=kind.slug,
        scope="company",
        permission="masters.manage",
        columns=_columns_for(kind),
        natural_key=_key_for(kind),
        exists=_exists_for(kind),
        commit_row=_commit_for(kind),
    )


# Answer lists import their name and description; the items are edited on the list itself.
IMPORTS: list[ImportSpec] = [_spec(kind) for kind in KINDS.values()]
