"""Excel and CSV import (CONTRACTS section 4.18, E11, AS-15). Inserts only, never updates.

An app declares ``IMPORTS = [ImportSpec(...)]`` in its ``imports.py``. The generic endpoints do
the rest: ``schema``, ``template``, ``parse``, ``validate`` and ``commit``, for company scope
(``/api/v1/c/<co>/imports/<entity>/...``) and global scope (``/api/v1/imports/<entity>/...``).

Rows are validated against the column types, then committed one by one in their own savepoint
through the app's own create service (``commit_row``), so every rule of that service applies. A row
that already exists is skipped (``skipped_duplicate``), never changed. Validating a file twice
returns the same batch; committing a batch twice creates nothing new.
"""

from __future__ import annotations

import csv
import datetime as dt
import decimal
import hashlib
import io
import itertools
import json
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction

from core import storage
from core.errors import DomainError, NotFound, ValidationFailed
from core.formatting import fmt_date
from core.normalize import normalize_phone

MAX_ROWS = 5000
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_COLS = 200
ZIP_MAX_UNCOMPRESSED = 50 * 1024 * 1024  # all members together
ZIP_MAX_RATIO = 100  # compressed : uncompressed, for members of 1 MiB or more
ZIP_RATIO_FLOOR = 1024 * 1024
READ_ROW_LIMIT = MAX_ROWS + 3  # header + example row + MAX_ROWS + one to prove it is too many
COLUMN_TYPES = ("text", "email", "phone", "date", "number", "enum", "boolean", "relation")
_KEY = re.compile(r"^[a-z][A-Za-z0-9]*$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LOST_ZERO = re.compile(r"^\d+\.0+$")  # what a number cell becomes when the zeros were lost
_YES, _NO = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}


class DuplicateRow(Exception):  # noqa: N818 - reads better as a verdict than an error
    """Raise from ``commit_row`` when the row already exists: it is skipped, not failed.

    ``after`` (optional) is called once the row's savepoint has rolled back, so a record of the
    refusal (an event) is not rolled back with it.
    """

    def __init__(self, *args, after=None):
        super().__init__(*args)
        self.after = after


@dataclass
class ImportColumn:
    key: str
    header: str
    type: str = "text"
    required: bool = False
    help: str = ""
    example: str = ""
    # enum: list of values or (value, label); relation: callable(ctx) -> list of (value, label)
    choices: list | Callable[[Any], list] | None = None
    # text only: a code that must stay text (leading zeros). The template formats the column as
    # text, an upload with a number in it is refused, and "412.0" is refused as a lost zero.
    as_text: bool = False


@dataclass
class ImportSpec:
    entity: str
    scope: str  # "company" | "global"
    permission: str
    columns: list[ImportColumn]
    natural_key: Callable[[dict, Any], tuple]  # duplicate detection, inside the file
    commit_row: Callable[[dict, Any, Any], Any]  # (row, ctx, batch) -> created object
    exists: Callable[[tuple, Any], bool] | None = None  # optional: does that key exist already?
    # Optional: turns the *cleaned* values of a row into what may be kept (e.g. keyed hash and
    # masked copy instead of an email). It runs after ``natural_key`` and ``exists`` and before the
    # row is stored in ``ImportBatch.rows``, so ``commit_row`` receives the redacted values and the
    # batch never holds the plain ones. It must cope with missing (None) values. Default: as is.
    redact_row: Callable[[dict], dict] | None = None
    # Optional: (cleaned values, ctx) -> {column key: [messages]} for a valid row that the import
    # will still accept but changes (for example, values that are ignored). Shown, never blocking.
    warn_row: Callable[[dict, Any], dict[str, list[str]]] | None = None
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        for column in self.columns:
            # Column keys travel as JSON object keys, which the camelCase layer rewrites:
            # lowerCamelCase keys survive the round trip, snake_case ones would not.
            if not _KEY.match(column.key) or column.type not in COLUMN_TYPES:
                raise ValueError(
                    f"Import {self.entity}: column '{column.key}' needs a lowerCamelCase key "
                    f"and one of the types {COLUMN_TYPES}"
                )


def all_specs() -> list[ImportSpec]:
    specs: list[ImportSpec] = []
    for name in settings.HRMS_APPS:
        specs.extend(getattr(import_module(f"apps.{name}.imports"), "IMPORTS", []))
    return specs


def get_spec(entity: str, scope: str) -> ImportSpec:
    for spec in all_specs():
        if spec.entity == entity and spec.scope == scope:
            return spec
    raise NotFound("We could not find that kind of import.")


def column_choices(column: ImportColumn, ctx) -> list[tuple[str, str]]:
    raw = column.choices(ctx) if callable(column.choices) else (column.choices or [])
    return [
        (str(c[0]), str(c[1])) if isinstance(c, (tuple, list)) else (str(c), str(c)) for c in raw
    ]


def schema_payload(spec: ImportSpec, ctx) -> dict:
    columns = []
    for col in spec.columns:
        item = {
            "key": col.key,
            "header": col.header,
            "type": col.type,
            "required": col.required,
            "help": col.help,
            "example": col.example,
        }
        if getattr(col, "as_text", False):
            item["as_text"] = True
        if col.type == "enum":
            item["choices"] = [label for _, label in column_choices(col, ctx)]
        elif col.type == "relation":
            item["choices"] = [label for _, label in column_choices(col, ctx)]
        elif col.type == "boolean":
            item["choices"] = ["Yes", "No"]
        columns.append(item)
    return {"entity": spec.entity, "columns": columns, "maxRows": MAX_ROWS}


# --- cell validation ---


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def clean_cell(column: ImportColumn, raw: Any, ctx) -> Any:
    """Return the cleaned value; raise ``ValueError(message)`` for an unusable one."""
    if _blank(raw):
        if column.required:
            raise ValueError("This is required.")
        return None
    text = raw.strip() if isinstance(raw, str) else raw
    kind = column.type
    if kind == "text":
        value = str(text).strip()
        if len(value) > 500:
            raise ValueError("Use 500 characters or fewer.")
        if getattr(column, "as_text", False) and _LOST_ZERO.match(value):
            raise ValueError(f"Format the {column.header} column as text.")
        return value
    if kind == "email":
        value = str(text).strip().lower()
        if not _EMAIL.match(value):
            raise ValueError("Enter a valid email address.")
        return value
    if kind == "phone":
        try:
            return normalize_phone(str(text))
        except ValidationFailed:
            raise ValueError("Enter a valid phone number.") from None
    if kind == "date":
        if isinstance(text, dt.datetime):
            return text.date().isoformat()
        if isinstance(text, dt.date):
            return text.isoformat()
        try:
            return dt.datetime.strptime(str(text), "%d-%m-%Y").date().isoformat()
        except ValueError:
            raise ValueError("Use the date format DD-MM-YYYY.") from None
    if kind == "number":
        try:
            number = decimal.Decimal(str(text).replace(",", ""))
            if not number.is_finite():
                raise decimal.InvalidOperation
        except decimal.InvalidOperation:
            raise ValueError("Enter a number.") from None
        return int(number) if number == number.to_integral_value() else float(number)
    if kind == "boolean":
        lowered = str(text).strip().lower()
        if lowered in _YES:
            return True
        if lowered in _NO:
            return False
        raise ValueError("Answer Yes or No.")
    if kind in {"enum", "relation"}:
        options = column_choices(column, ctx)
        lowered = str(text).strip().lower()
        for value, label in options:
            if lowered in {value.lower(), label.lower()}:
                return value
        raise ValueError("Pick one of the allowed values.")
    raise ValueError("Unsupported column type.")


def _snake(key: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()


def _lookup(row: dict, key: str) -> Any:
    """The camel-case parser may have turned ``employeeId`` into ``employee_id`` on the way in."""
    if key in row:
        return row[key]
    return row.get(_snake(key))


def validate_rows(spec: ImportSpec, rows: list[dict], ctx) -> list[dict]:
    """One result per row: ``{index, status, values, errors}``; status valid|invalid|duplicate."""
    results: list[dict] = []
    seen: set[tuple] = set()
    for index, raw_row in enumerate(rows):
        values: dict[str, Any] = {}
        errors: dict[str, list[str]] = {}
        for col in spec.columns:
            try:
                values[col.key] = clean_cell(col, _lookup(raw_row or {}, col.key), ctx)
            except ValueError as exc:
                errors[col.key] = [str(exc)]
        status = "invalid" if errors else "valid"
        if not errors:
            key = tuple(spec.natural_key(values, ctx))
            if key in seen or (spec.exists is not None and spec.exists(key, ctx)):
                status = "duplicate"
            seen.add(key)
        warnings = spec.warn_row(values, ctx) if spec.warn_row and not errors else {}
        if spec.redact_row is not None:
            values = spec.redact_row(values)
        result = {"index": index, "status": status, "values": values, "errors": errors}
        if warnings:
            result["warnings"] = warnings
        results.append(result)
    return results


# --- files ---


def _cell_text(value: Any) -> Any:
    if isinstance(value, dt.datetime):
        return fmt_date(value)
    if isinstance(value, dt.date):
        return fmt_date(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        return value.strip()
    return "" if value is None else value


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _text_column_positions(headers: list[str], spec: ImportSpec | None) -> list[int]:
    """Positions of the file columns that map to a ``as_text`` column (by header or key)."""
    if spec is None:
        return []
    wanted = {
        _norm(n) for c in spec.columns if getattr(c, "as_text", False) for n in (c.header, c.key)
    }
    return [i for i, h in enumerate(headers) if _norm(h) in wanted]


def parse_upload(filename: str, data: bytes, spec: ImportSpec | None = None) -> dict:
    """``{"headers": [...], "rows": [{header: value}]}`` from an .xlsx or .csv upload."""
    if not data:
        raise ValidationFailed("That file is empty.", code="FILE_EMPTY")
    if len(data) > MAX_FILE_BYTES:
        raise ValidationFailed("That file is larger than 5 MB.", code="FILE_TOO_LARGE")
    lower = (filename or "").lower()
    if lower.endswith(".xlsx"):
        check_zip_limits(data)  # before anything opens the workbook
        if storage.sniff(data) != "xlsx":
            raise ValidationFailed(
                "That is not a real Excel file. Save it as .xlsx and try again.",
                code="FILE_CONTENT_MISMATCH",
            )
        table = _read_xlsx(data)
    elif lower.endswith(".csv"):
        if b"\x00" in data[:4096]:
            raise ValidationFailed("That is not a CSV file.", code="FILE_CONTENT_MISMATCH")
        table = _read_csv(data)
    else:
        raise ValidationFailed("Upload an .xlsx or .csv file.", code="FILE_TYPE_NOT_ALLOWED")
    if not table:
        raise ValidationFailed("The file has no header row.", code="VALIDATION_ERROR")
    headers = [str(_cell_text(h)) for h in table[0]]
    rows = []
    example = [c.example for c in spec.columns] if spec else None
    text_columns = _text_column_positions(headers, spec)
    for position, cells in enumerate(table[1:]):
        for at in text_columns:
            cell = cells[at] if at < len(cells) else None
            if isinstance(cell, (int, float)) and not isinstance(cell, bool):
                raise ValidationFailed(
                    f"Row {position + 2}: Format the {headers[at]} column as text, so that "
                    "leading zeros are kept, and enter the values again.",
                    code="VALIDATION_ERROR",
                )
        values = [_cell_text(c) for c in cells]
        values += [""] * (len(headers) - len(values))
        if all(v == "" for v in values):
            continue
        if (
            position == 0
            and example
            and [str(v) for v in values[: len(example)]] == [str(e) for e in example]
        ):
            continue  # the untouched example row from our template
        rows.append(dict(zip(headers, values, strict=False)))
        if len(rows) > MAX_ROWS:
            raise ValidationFailed(
                f"A file can have at most {MAX_ROWS} rows. Split it and import in parts.",
                code="TOO_MANY_ROWS",
            )
    return {"headers": headers, "rows": rows}


def check_zip_limits(data: bytes) -> None:
    """Refuse a deflate bomb before any XML is parsed: an .xlsx is a zip, and a few kilobytes can
    unpack to gigabytes. Sizes come from the zip directory, and the zip reader never delivers more
    than the declared size, so they can be trusted for this purpose."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
    except zipfile.BadZipFile:
        return  # not a zip at all: the content check reports that
    too_big = ValidationFailed(
        "That file unpacks to far more than a normal spreadsheet. Save a plain copy and try again.",
        code="FILE_TOO_LARGE",
    )
    if sum(m.file_size for m in members) > ZIP_MAX_UNCOMPRESSED:
        raise too_big
    for member in members:
        if member.file_size >= ZIP_RATIO_FLOOR and (
            member.compress_size == 0 or member.file_size / member.compress_size > ZIP_MAX_RATIO
        ):
            raise too_big


def _read_xlsx(data: bytes) -> list[list]:
    from openpyxl import load_workbook

    try:
        # Formulas stay text. A file can *declare* a sheet of A1:XFD1048576 in a few hundred bytes,
        # so the declared size is thrown away and we read only what we will accept.
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
        sheet = workbook.worksheets[0]
        sheet.reset_dimensions()
        table = []
        for row in sheet.iter_rows(
            min_row=1, max_row=READ_ROW_LIMIT, max_col=MAX_COLS, values_only=True
        ):
            values = list(row)
            while values and values[-1] in (None, ""):  # iter_rows pads every row to max_col
                values.pop()
            table.append(values)
        workbook.close()
        return table
    except Exception:  # noqa: BLE001 - any parser failure is "not a usable workbook"
        raise ValidationFailed(
            "We could not read that Excel file. Open it, save it again and retry.",
            code="FILE_CONTENT_MISMATCH",
        ) from None


def _read_csv(data: bytes) -> list[list]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    reader = csv.reader(io.StringIO(text))
    return [row[:MAX_COLS] for row in itertools.islice(reader, READ_ROW_LIMIT)]


def build_template(spec: ImportSpec, ctx) -> bytes:
    """The .xlsx a user fills in: header, one marked example row, drop-downs, a Columns sheet."""
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    sheet = wb.active
    sheet.title = "Import"
    lists = wb.create_sheet("Lists")
    lists.sheet_state = "hidden"
    info = wb.create_sheet("Columns")
    info.append(["Key", "Header", "Type", "Required", "Help", "Example", "Allowed values"])
    bold = Font(bold=True)
    for letter, col in enumerate(spec.columns, start=1):
        head = sheet.cell(row=1, column=letter, value=col.header)
        head.font = bold
        head.fill = PatternFill("solid", fgColor="DDE3EE")
        example = sheet.cell(row=2, column=letter, value=col.example)
        example.font = Font(italic=True, color="808080")
        example.fill = PatternFill("solid", fgColor="F3F3F3")
        if letter == 1:
            example.comment = Comment("Example row. Replace or delete it before uploading.", "HRMS")
        sheet.column_dimensions[get_column_letter(letter)].width = max(14, len(col.header) + 4)
        options: list[str] = []
        if col.type in {"enum", "relation"}:
            options = [label for _, label in column_choices(col, ctx)]
        elif col.type == "boolean":
            options = ["Yes", "No"]
        if options:
            for row_no, option in enumerate(options, start=1):
                lists.cell(row=row_no, column=letter, value=option)
            ref = (
                f"Lists!${get_column_letter(letter)}$1:${get_column_letter(letter)}${len(options)}"
            )
            validation = DataValidation(
                type="list", formula1=f"={ref}", allow_blank=not col.required
            )
            sheet.add_data_validation(validation)
            validation.add(
                f"{get_column_letter(letter)}2:{get_column_letter(letter)}{MAX_ROWS + 1}"
            )
        if col.type == "date":
            for row_no in range(2, 3):
                sheet.cell(row=row_no, column=letter).number_format = "@"
        if getattr(
            col, "as_text", False
        ):  # the whole column is text, so typed IDs keep their leading zeros
            sheet.column_dimensions[get_column_letter(letter)].number_format = "@"
            example.number_format = "@"
        info.append(
            [
                col.key,
                col.header,
                col.type,
                "Yes" if col.required else "No",
                col.help,
                col.example,
                ", ".join(options),
            ]  # fmt: skip
        )
    for cell in info[1]:
        cell.font = bold
    info.column_dimensions["E"].width = 50
    for row in info.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# --- batches ---


def batch_checksum(spec: ImportSpec, rows: list[dict]) -> str:
    """SHA-256 computed here, from the entity and the rows received, never taken from the client:
    the same file gives the same batch, and nobody can pick a value to land on another's batch."""
    canonical = json.dumps(
        {"entity": spec.entity, "rows": rows}, sort_keys=True, default=str, separators=(",", ":")
    )
    if spec.redact_row is not None:
        # The rows hold what ``redact_row`` exists to keep out of the database: a plain SHA-256 of
        # them could be guessed offline, so the checksum of such an import is keyed.
        from core.crypto import keyed_hash

        return keyed_hash(canonical, purpose="token")
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_batch(spec: ImportSpec, ctx, *, filename: str, rows: list[dict]):
    """Validate and store. The same rows from the same user return the same batch, re-validated."""
    from core.models import ImportBatch

    if len(rows) > MAX_ROWS:
        raise ValidationFailed(f"A file can have at most {MAX_ROWS} rows.", code="TOO_MANY_ROWS")
    company = ctx.company if spec.scope == "company" else None
    with transaction.atomic():
        batch, _ = ImportBatch.objects.select_for_update().get_or_create(
            company=company,
            entity=spec.entity,
            checksum=batch_checksum(spec, rows),
            created_by=ctx.user,
            defaults={"filename": filename[:255]},
        )
        results = validate_rows(spec, rows, ctx)
        previous = {r["index"]: r for r in batch.rows}
        for result in results:
            old = previous.get(result["index"])
            if old and old.get("status") == "created":
                result["status"], result["id"] = (
                    "created",
                    old.get("id"),
                )  # never re-offer a created row
        batch.rows = results
        batch.filename = filename[:255] or batch.filename
        batch.counts = _counts(results)
        batch.save()
    return batch


def _counts(results: list[dict]) -> dict:
    counts = {"total": len(results), "valid": 0, "invalid": 0, "duplicate": 0, "created": 0}
    for r in results:
        key = {"skipped_duplicate": "duplicate", "failed": "invalid"}.get(r["status"], r["status"])
        counts[key] = counts.get(key, 0) + 1
    return counts


def commit_batch(spec: ImportSpec, ctx, *, batch_id, row_indexes: list[int]) -> dict:
    import copy
    import dataclasses

    from core.events import record_event
    from core.models import ImportBatch

    if dataclasses.is_dataclass(ctx):
        import_ctx = dataclasses.replace(ctx, source="import")
    else:
        import_ctx = copy.copy(ctx)
        import_ctx.source = "import"
    with transaction.atomic():
        batch = (
            ImportBatch.objects.select_for_update()
            .filter(pk=batch_id, entity=spec.entity, created_by=ctx.user)
            .filter(company=ctx.company if spec.scope == "company" else None)
            .first()
        )
        if batch is None:
            raise NotFound("We could not find that import. Upload the file again.")
        by_index = {r["index"]: r for r in batch.rows}
        out: list[dict] = []
        created = skipped = failed = 0
        for index in dict.fromkeys(row_indexes):
            row = by_index.get(index)
            if row is None:
                out.append(
                    {"index": index, "status": "failed", "errors": {"row": ["No such row."]}}
                )
                failed += 1
                continue
            if row["status"] == "created":  # committing again changes nothing
                out.append({"index": index, "status": "created", "id": row.get("id")})
                continue
            if row["status"] == "duplicate" or row["status"] == "skipped_duplicate":
                row["status"] = "skipped_duplicate"
                out.append({"index": index, "status": "skipped_duplicate"})
                skipped += 1
                continue
            if row["status"] != "valid":
                out.append({"index": index, "status": "failed", "errors": row.get("errors") or {}})
                failed += 1
                continue
            try:
                with transaction.atomic():
                    obj = spec.commit_row(row["values"], import_ctx, batch)
            except (DuplicateRow, IntegrityError) as exc:
                after = getattr(exc, "after", None)
                if after is not None:
                    after()
                row["status"] = "skipped_duplicate"
                out.append({"index": index, "status": "skipped_duplicate"})
                skipped += 1
            except DomainError as exc:
                errors = exc.field_errors or {"row": [exc.detail]}
                row["status"], row["errors"] = "failed", errors
                out.append({"index": index, "status": "failed", "errors": errors})
                failed += 1
            else:
                row["status"], row["id"] = "created", str(getattr(obj, "pk", obj))
                out.append({"index": index, "status": "created", "id": row["id"]})
                created += 1
        batch.rows = list(by_index.values())
        batch.counts = _counts(batch.rows)
        batch.state = ImportBatch.STATE_COMMITTED
        batch.save()
        record_event(
            event_type="import.committed",
            actor=ctx.user,
            company=ctx.company if spec.scope == "company" else None,
            subject=batch,
            request=None,
            payload={
                "entity": spec.entity,
                "import_batch_id": str(batch.id),
                "created": created,
                "skipped_duplicate": skipped,
                "failed": failed,
            },
        )
    return {"created": created, "skippedDuplicate": skipped, "failed": failed, "rows": out}
