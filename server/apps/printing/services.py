"""Printing: build sheets and the merged resumes PDF, and log every print (H15, AS-18).

Every call that hands out sheet data or resumes records an event with the subject ids:
``printing.sheet.printed`` (one per candidate sheet) and ``document.printed`` (one per resume in the
merged PDF). A sheet that carries decrypted compensation answers also records
``pii.compensation_unmasked`` (C12), because the print is the only reason it was read.
"""

from __future__ import annotations

import datetime as dt
import io
from typing import Any

from django.utils import timezone
from pypdf import PdfReader

from apps.applications.models import Answer, Application
from apps.applications.scoping import get_application_for, visible_applications
from apps.applications.selectors import Viewer, with_related
from apps.applications.services.access import record_contact_page
from apps.assessments.selectors import batch_interviews, get_batch_for
from apps.interviews.models import Interview, InterviewBatch
from apps.printing.sheets import sheet_payload
from core import storage
from core.errors import Conflict, StateNotAllowed
from core.events import record_event
from core.formatting import fmt_datetime, to_ist
from core.models import Document
from core.pdf import merge_pdfs

PRINT_KEY = "applications.print"
MERGE_CHUNK = 40  # merge_pdfs takes at most 50 parts per call
# Limits of the merged resumes PDF (U26 C4, M1). A day past the day caps is refused with 409; one
# file past the per-file caps is skipped. DAY_MAX_PAGES equals merge_pdfs' own page limit.
RESUME_MAX_BYTES = 10 * 1024 * 1024
RESUME_MAX_PAGES = 30
DAY_MAX_PAGES = 500
DAY_MAX_BYTES = 50 * 1024 * 1024
SKIPPED_LIST_MAX = 50


def footer_text(printed_by: str, printed_at: dt.datetime) -> str:
    """The H15 footer, the same words the browser prints."""
    return f"Printed by {printed_by} on {fmt_datetime(to_ist(printed_at))} · Confidential"


def _log_sheet(ctx, application: Application, compensation_ids, *, scope: str, batch, request):
    record_event(
        event_type="printing.sheet.printed",
        actor=ctx.actor,
        company=ctx.company,
        subject=application,
        request=request,
        source=ctx.source,
        payload={
            "number": application.number,
            "scope": scope,
            **({"batch_id": str(batch.pk)} if batch is not None else {}),
        },
    )
    if compensation_ids:
        record_event(
            event_type="pii.compensation_unmasked",
            actor=ctx.actor,
            company=ctx.company,
            subject=application,
            request=request,
            source=ctx.source,
            payload={
                "reason": "Printed on the interview sheet",
                "question_ids": sorted(compensation_ids),
                "number": application.number,
            },
        )


def _contact_logged(ctx, sheets: list[dict], *, screen: str, request) -> None:
    rows = [{"contact_masked": s["summary"]["contactMasked"]} for s in sheets]
    record_contact_page(ctx, rows, screen=screen, request=request)


def single_sheet(ctx, application_id, *, request=None) -> dict[str, Any]:
    """One candidate's sheet. 404 outside the caller's scope, 403 without ``applications.print``."""
    application = get_application_for(ctx, application_id, need=PRINT_KEY)
    application = with_related(Application.objects.filter(pk=application.pk)).get()
    now = timezone.now()
    viewer = Viewer(ctx)
    sheet, compensation_ids = sheet_payload(ctx, application, viewer, printed_at=now)
    _log_sheet(ctx, application, compensation_ids, scope="single", batch=None, request=request)
    _contact_logged(ctx, [sheet], screen="print_sheet", request=request)
    return sheet


def _batch_rows(ctx, batch: InterviewBatch) -> list[tuple[Interview, Application]]:
    """The day's printable candidates in slot order (the caller's print scope only)."""
    allowed = {
        a.pk: a
        for a in with_related(visible_applications(ctx, need=PRINT_KEY)).filter(
            pk__in=batch_interviews(batch).values("application_id")
        )
    }
    return [
        (iv, allowed[iv.application_id])
        for iv in batch_interviews(batch)
        if iv.application_id in allowed
    ]


def batch_sheets(ctx, batch_id, *, request=None) -> dict[str, Any]:
    """Every sheet of an interview day, in slot order."""
    batch = get_batch_for(ctx, batch_id, need=PRINT_KEY)
    now = timezone.now()
    viewer = Viewer(ctx)
    sheets: list[dict] = []
    for interview, application in _batch_rows(ctx, batch):
        sheet, compensation_ids = sheet_payload(
            ctx, application, viewer, printed_at=now, interview=interview
        )
        _log_sheet(ctx, application, compensation_ids, scope="batch", batch=batch, request=request)
        sheets.append(sheet)
    _contact_logged(ctx, sheets, screen="print_batch", request=request)
    return {
        "batchId": str(batch.pk),
        "printedBy": ctx.user.full_name if ctx.user else "",
        "printedAt": sheets[0]["printedAt"] if sheets else now.isoformat().replace("+00:00", "Z"),
        "sheets": sheets,
    }


def _resume_document(ctx, application: Application) -> Document | None:
    """The application's resume if it is a stored PDF of this company that belongs to it."""
    value = (
        Answer.objects.filter(application=application, question_id="qresume", sensitive=False)
        .values_list("value", flat=True)
        .first()
    )
    if not (isinstance(value, list) and value and isinstance(value[0], dict)):
        return None
    document_id = value[0].get("documentId")
    if not document_id:
        return None
    try:
        document = Document.objects.filter(
            pk=document_id,
            company=ctx.company,
            owner_type="application.resume",
            owner_id=application.pk,
            status="active",
        ).first()
    except (ValueError, TypeError):
        return None
    if document is None or document.content_type != "application/pdf":
        return None
    return document


def _preflight(document: Document) -> tuple[bytes, int] | None:
    """One resume, checked and cleaned on its own: ``(clean_bytes, pages)`` or ``None`` when it
    must be skipped (too large, encrypted, damaged, too many pages). The single-part merge is the
    same code path as the final merge, so a file that passes here cannot fail the day's merge, and
    its output has the active content (actions, annotations) stripped."""
    if document.size_bytes > RESUME_MAX_BYTES:
        return None
    data = storage.read_bytes(document)
    if len(data) > RESUME_MAX_BYTES or not data.startswith(b"%PDF-"):
        return None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            return None
        pages = len(reader.pages)
        if pages == 0 or pages > RESUME_MAX_PAGES:
            return None
        return merge_pdfs([data]), pages
    except Exception:  # noqa: BLE001 - pypdf raises many types for damaged files
        return None


def merged_resumes(ctx, batch_id, *, request=None) -> tuple[bytes, dict[str, Any], InterviewBatch]:
    """One PDF of the day's resumes in slot order, stamped with the H15 footer on every page.

    A candidate without a stored PDF resume, or whose file is encrypted, damaged or over the
    per-file limits, is skipped (``skipped`` count and their application numbers; numbers are not
    personal data). The day as a whole is capped (``DAY_MAX_PAGES`` / ``DAY_MAX_BYTES``): past it
    the call is a 409 with a clear message. Raises ``StateNotAllowed`` when nothing could be merged.
    """
    batch = get_batch_for(ctx, batch_id, need=PRINT_KEY)
    now = timezone.now()
    parts: list[bytes] = []
    documents: list[Document] = []
    skipped_numbers: list[str] = []
    total_bytes = total_pages = 0
    for _interview, application in _batch_rows(ctx, batch):
        document = _resume_document(ctx, application)
        checked = _preflight(document) if document is not None else None
        if checked is None:
            skipped_numbers.append(application.number)
            continue
        clean, pages = checked
        total_bytes += len(clean)
        total_pages += pages
        if total_pages > DAY_MAX_PAGES or total_bytes > DAY_MAX_BYTES:
            raise Conflict(
                f"This day's resumes are too large to merge in one PDF (over {DAY_MAX_PAGES} "
                f"pages or {DAY_MAX_BYTES // (1024 * 1024)} MB). Print the resumes of fewer "
                "candidates, or print them one by one.",
                code="RESUMES_TOO_LARGE",
            )
        parts.append(clean)
        documents.append(document)
    if not parts:
        raise StateNotAllowed("There are no resumes to print for this interview day.")
    chunks = [merge_pdfs(parts[i : i + MERGE_CHUNK]) for i in range(0, len(parts), MERGE_CHUNK)]
    footer = footer_text(ctx.user.full_name if ctx.user else "", now)
    pdf = merge_pdfs(chunks, footer=footer)
    for document in documents:
        record_event(
            event_type="document.printed",
            actor=ctx.actor,
            company=ctx.company,
            subject=document,
            request=request,
            source=ctx.source,
            # ids and kind only: a file name is personal data (L5)
            payload={
                "document_id": str(document.pk),
                "kind": document.owner_type,
                "batch_id": str(batch.pk),
            },
        )
    counts = {
        "merged": len(parts),
        "skipped": len(skipped_numbers),
        "skipped_numbers": skipped_numbers[:SKIPPED_LIST_MAX],
    }
    return pdf, counts, batch
