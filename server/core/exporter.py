"""Excel and CSV export (CONTRACTS section 4.18, D10, C12).

* file name ``<Screen>_<company code>_<DD-MM-YYYY_HHmm>.xlsx`` (IST)
* real Excel dates formatted DD-MM-YYYY, real numbers, rupee amounts with Indian grouping
* every text cell that starts with ``= + - @`` (or a tab / carriage return) is prefixed with ``'``
  so a spreadsheet never runs it as a formula
* rows arrive already masked for the viewer (selectors do the masking, never the exporter)
* more than 5,000 rows: a heavy Celery job builds the file, it is stored as a Document, the user
  gets an ``export.ready`` notification and the request returns ``202 {"jobRunId"}``
* every export records ``export.downloaded`` with screen, filters (``search`` is redacted) and rows
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import import_module
from typing import Any, Literal

from django.http import HttpResponse, QueryDict
from rest_framework.response import Response

from core.errors import ValidationFailed
from core.events import record_event
from core.filters import FilterSpec, apply_filters
from core.formatting import fmt_date, fmt_datetime, to_ist
from core.ratelimit import throttle
from core.views import CompanyAPIView

ASYNC_THRESHOLD = 5000
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV = "text/csv; charset=utf-8"
_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")
INDIAN_MONEY_FORMAT = "[>=10000000]##\\,##\\,##\\,##0;[>=100000]##\\,##\\,##0;##,##0"
_IGNORED_PARAMS = {"cursor", "columns", "format", "pageSize"}


@dataclass
class ExportColumn:
    key: str
    header: str
    kind: Literal["text", "date", "datetime", "number", "money"] = "text"


def escape_cell(value: Any) -> Any:
    """Defuse spreadsheet formulas in text (the apostrophe is not shown by Excel)."""
    if isinstance(value, str) and value.startswith(_DANGEROUS):
        return "'" + value
    return value


def export_filename(
    screen: str, company_code: str, fmt: str, now: dt.datetime | None = None
) -> str:
    stamp = to_ist(now or dt.datetime.now(dt.UTC)).strftime("%d-%m-%Y_%H%M")
    safe = re.sub(r"[^A-Za-z0-9]+", "", screen.title()) or "Export"
    return f"{safe}_{company_code}_{stamp}.{fmt}"


def _as_date(value: Any) -> dt.date | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return to_ist(value).date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _as_datetime(value: Any) -> dt.datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return to_ist(value)
    try:
        return to_ist(dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except ValueError:
        return None


def build_xlsx(rows: Iterable[dict], columns: list[ExportColumn], sheet_title: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    sheet = wb.active
    sheet.title = re.sub(r"[\[\]:*?/\\]", " ", sheet_title)[:31] or "Export"
    sheet.append([c.header for c in columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    count = 0
    for row in rows:
        count += 1
        cells = []
        for col in columns:
            value = row.get(col.key)
            if col.kind == "date":
                value = _as_date(value)
            elif col.kind == "datetime":
                local = _as_datetime(value)
                value = local.replace(tzinfo=None) if local else None  # Excel has no time zones
            elif col.kind in {"number", "money"}:
                value = (
                    value if isinstance(value, (int, float)) or value is None else _number(value)
                )
            else:
                value = escape_cell(
                    value if value is None or isinstance(value, str) else str(value)
                )
            cells.append(value)
        sheet.append(cells)
    for index, col in enumerate(columns, start=1):
        letter = get_column_letter(index)
        sheet.column_dimensions[letter].width = max(12, min(40, len(col.header) + 4))
        fmt = {
            "date": "DD-MM-YYYY",
            "datetime": "DD-MM-YYYY hh:mm AM/PM",
            "money": INDIAN_MONEY_FORMAT,
        }.get(col.kind)
        if fmt:
            for cell in sheet[letter][1:]:
                cell.number_format = fmt
    sheet.freeze_panes = "A2"
    if count:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{count + 1}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _number(value: Any) -> Any:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return escape_cell(str(value))
    return int(number) if number.is_integer() else number


def build_csv(rows: Iterable[dict], columns: list[ExportColumn]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([escape_cell(c.header) for c in columns])
    for row in rows:
        line = []
        for col in columns:
            value = row.get(col.key)
            if col.kind == "date":
                day = _as_date(value)
                value = fmt_date(day) if day else ""
            elif col.kind == "datetime":
                local = _as_datetime(value)
                value = fmt_datetime(local) if local else ""
            elif value is None:
                value = ""
            line.append(escape_cell(value) if isinstance(value, str) else value)
        writer.writerow(line)
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")  # BOM so Excel reads it as UTF-8


SECRET_PARAMS = ("search", "q")


def split_query(params: QueryDict) -> tuple[str, str]:
    """(query string without search text, encrypted search text).

    The job row is readable by the System health screen, and search text often holds phone numbers
    or emails, so it is stored encrypted and only the worker puts it back."""
    from base64 import urlsafe_b64encode

    from core.crypto import encrypt_json

    clean = params.copy()
    hidden = {}
    for key in SECRET_PARAMS:
        if key in clean:
            hidden[key] = params.get(key)
            clean.pop(key)
    secret = urlsafe_b64encode(encrypt_json(hidden)).decode() if hidden else ""
    return clean.urlencode(), secret


def join_query(query: str, secret: str) -> QueryDict:
    from base64 import urlsafe_b64decode

    from core.crypto import decrypt_json

    params = QueryDict(query, mutable=True)
    if secret:
        for key, value in decrypt_json(urlsafe_b64decode(secret.encode())).items():
            params[key] = value
    return params


def safe_filters(params: QueryDict | dict) -> dict:
    items = params.items() if hasattr(params, "items") else []
    return {k: v for k, v in items if k not in _IGNORED_PARAMS}  # redaction of search: events


def _file_response(data: bytes, fmt: str, filename: str) -> HttpResponse:
    response = HttpResponse(data, content_type=XLSX if fmt == "xlsx" else CSV)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def export_response(
    *,
    rows: Iterable[dict],
    columns: list[ExportColumn],
    screen: str,
    ctx,
    request,
    fmt: Literal["xlsx", "csv"],
) -> HttpResponse | Response:
    """Build the file for rows the viewer may see. Above 5,000 rows the file is stored and the
    user is notified instead (a materialised iterable cannot be re-run by a worker, so this
    generic path builds it in-process; ``ListExportView`` hands the work to a heavy Celery job)."""
    if fmt not in {"xlsx", "csv"}:
        raise ValidationFailed("Choose xlsx or csv.", field_errors={"format": ["Use xlsx or csv."]})
    materialised = rows if isinstance(rows, list) else list(rows)
    filters = safe_filters(getattr(request, "query_params", {}))
    record_event(
        event_type="export.downloaded",
        company=ctx.company,
        request=request,
        payload={
            "screen": screen,
            "filters": filters,
            "row_count": len(materialised),
            "format": fmt,
        },
    )
    if len(materialised) > ASYNC_THRESHOLD:
        run = store_export(
            rows=materialised, columns=columns, screen=screen, ctx=ctx, request=request
        )
        return Response({"job_run_id": str(run.id)}, status=202)
    filename = export_filename(screen, ctx.company.code, fmt)
    data = (
        build_xlsx(materialised, columns, screen)
        if fmt == "xlsx"
        else build_csv(materialised, columns)
    )
    return _file_response(data, fmt, filename)


def store_export(
    *, rows: list[dict], columns: list[ExportColumn], screen: str, ctx, request=None, run=None
):
    """Large export: build the .xlsx, keep it as a Document, record a JobRun, notify the user."""
    from django.utils import timezone

    from core import registries, storage
    from core.models import JobRun

    if run is None:
        run = JobRun.objects.create(
            name="core.export", started_at=timezone.now(), state="running",
            counts={"screen": screen, "rows": len(rows)}, triggered_by=ctx.user,
        )  # fmt: skip
    try:
        data = build_xlsx(rows, columns, screen)
        document = storage.put_file(
            data=data,
            filename=export_filename(screen, ctx.company.code, "xlsx"),
            allowed={"xlsx"},
            max_bytes=200 * 1024 * 1024,
            owner_type="export",
            owner_id=run.id,
            company=ctx.company,
            kind="export",
            actor=ctx.user,
            request=request,
        )
    except Exception as exc:
        run.state, run.error, run.finished_at = "failed", f"{type(exc).__name__}", timezone.now()
        run.save()
        raise
    run.state, run.finished_at = "ok", timezone.now()
    run.counts = {**run.counts, "document_id": str(document.id)}
    run.save()
    registries.notifier.notify(
        company_id=ctx.company.id,
        user_ids=[ctx.user.id],
        type="export.ready",
        title=f"Your {screen} export is ready",
        body=f"{len(rows)} rows. Open it to download.",
        link=f"/api/v1/c/{ctx.company.slug}/documents/{document.id}/download",
        dedupe_key=f"export:{run.id}",
    )
    return run


def register_export_access() -> None:
    """Exports are private to the person who asked for them."""
    from core import registries

    registries.document_access.register(
        "export",
        lambda ctx, document, action: bool(
            getattr(ctx, "user", None) and document.uploaded_by_id == ctx.user.id
        ),
    )


# --- the list export helper ---


class ListExportView(CompanyAPIView):
    """``GET <list-path>/export?format=xlsx|csv&columns=a,b&<the list's own filters>``.

    Subclass and set ``permission``, ``screen``, ``columns``, ``filter_spec``; implement
    ``get_queryset(ctx)`` (already scoped and permission-aware) and ``row(obj, ctx)`` (a dict by
    column key, already masked). Exports over 5,000 rows run as a heavy job that re-runs this view's
    ``build_rows`` in a worker, so the subclass must be importable by its dotted path.
    """

    permission: str = ""
    screen: str = "Export"
    columns: list[ExportColumn] = []
    filter_spec: FilterSpec = FilterSpec()
    throttle_classes = [throttle("export", "20/m")]

    def get_queryset(self, ctx):  # pragma: no cover - subclass responsibility
        raise NotImplementedError

    def row(self, obj, ctx) -> dict:  # pragma: no cover - subclass responsibility
        raise NotImplementedError

    def selected_columns(self, params) -> list[ExportColumn]:
        wanted = [c.strip() for c in (params.get("columns") or "").split(",") if c.strip()]
        if not wanted:
            return list(self.columns)
        by_key = {c.key: c for c in self.columns}
        unknown = [k for k in wanted if k not in by_key]
        if unknown:
            raise ValidationFailed(
                f"Unknown column(s): {', '.join(unknown)}.",
                field_errors={"columns": ["Unknown column."]},
            )
        return [by_key[k] for k in wanted]

    def queryset_for(self, ctx, params):
        return apply_filters(self.get_queryset(ctx), params, self.filter_spec)

    def build_rows(self, ctx, params) -> Iterable[dict]:
        for obj in self.queryset_for(ctx, params).iterator(chunk_size=500):
            yield self.row(obj, ctx)

    def get(self, request, company):
        from core.errors import Forbidden

        ctx = request.ctx
        if not ctx.has(self.permission):
            raise Forbidden("You do not have permission to export this.")
        params = request.query_params
        fmt = (params.get("format") or "xlsx").lower()
        if fmt not in {"xlsx", "csv"}:
            raise ValidationFailed(
                "Choose xlsx or csv.", field_errors={"format": ["Use xlsx or csv."]}
            )
        columns = self.selected_columns(params)
        count = self.queryset_for(ctx, params).order_by().count()
        if count > ASYNC_THRESHOLD:
            return self.enqueue(request, ctx, params, columns, count)
        return export_response(
            rows=list(self.build_rows(ctx, params)),
            columns=columns,
            screen=self.screen,
            ctx=ctx,
            request=request,
            fmt=fmt,  # type: ignore[arg-type]
        )

    def enqueue(self, request, ctx, params, columns, count):
        from django.utils import timezone

        from core.jobs import enqueue_on_commit
        from core.models import JobRun
        from core.tasks import run_export

        record_event(
            event_type="export.downloaded",
            company=ctx.company,
            request=request,
            payload={
                "screen": self.screen,
                "filters": safe_filters(params),
                "row_count": count,
                "format": "xlsx",
            },
        )
        public_query, secret = split_query(params)  # once: search text never goes in plain
        run = JobRun.objects.create(
            name="core.export",
            started_at=timezone.now(),
            state="running",
            triggered_by=ctx.user,
            counts={
                "screen": self.screen,
                "rows": count,
                "view": f"{type(self).__module__}.{type(self).__qualname__}",
                "query": public_query,
                "secret": secret,
                "company_id": str(ctx.company.id),
                "columns": [c.key for c in columns],
            },
        )
        enqueue_on_commit(run_export, job_run_id=str(run.id))
        return Response({"job_run_id": str(run.id)}, status=202)


def load_view_class(dotted: str) -> type[ListExportView]:
    module_name, _, class_name = dotted.rpartition(".")
    view_class = getattr(import_module(module_name), class_name)
    if not (isinstance(view_class, type) and issubclass(view_class, ListExportView)):
        raise ValueError("Not an export view")
    return view_class


__all__ = [
    "ASYNC_THRESHOLD",
    "ExportColumn",
    "ListExportView",
    "escape_cell",
    "export_filename",
    "export_response",
]
