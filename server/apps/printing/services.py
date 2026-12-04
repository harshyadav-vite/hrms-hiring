"""Printing: build sheets and the merged resumes PDF, and log every print (H15, AS-18).

Every call that hands out sheet data or resumes records an event with the subject ids:
``printing.sheet.printed`` (one per candidate sheet) and ``document.printed`` (one per resume in the
merged PDF). A sheet that carries decrypted compensation answers also records
``pii.compensation_unmasked`` (C12), because the print is the only reason it was read.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from django.utils import timezone

from apps.applications.models import Answer, Application
from apps.applications.scoping import get_application_for, visible_applications
from apps.applications.selectors import Viewer, with_related
from apps.applications.services.access import record_contact_page
from apps.assessments.selectors import batch_interviews, get_batch_for
from apps.interviews.models import Interview, InterviewBatch
from apps.printing.sheets import sheet_payload
from core import storage
from core.errors import StateNotAllowed
from core.events import record_event
from core.formatting import fmt_datetime, to_ist
from core.models import Document
from core.pdf import merge_pdfs

PRINT_KEY = "applications.print"
MERGE_CHUNK = 40  # merge_pdfs takes at most 50 parts per call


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


def merged_resumes(ctx, batch_id, *, request=None) -> tuple[bytes, dict[str, int], InterviewBatch]:
    """One PDF of the day's resumes in slot order, stamped with the H15 footer on every page.

    Candidates without a stored PDF resume are skipped (counted in the second value). Raises
    ``StateNotAllowed`` when nothing could be merged.
    """
    batch = get_batch_for(ctx, batch_id, need=PRINT_KEY)
    now = timezone.now()
    parts: list[bytes] = []
    documents: list[Document] = []
    skipped = 0
    for _interview, application in _batch_rows(ctx, batch):
        document = _resume_document(ctx, application)
        if document is None:
            skipped += 1
            continue
        data = storage.read_bytes(document)
        if not storage.is_valid_pdf(data):
            skipped += 1
            continue
        parts.append(data)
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
            payload={"filename": document.original_filename, "batch_id": str(batch.pk)},
        )
    return pdf, {"merged": len(parts), "skipped": skipped}, batch
