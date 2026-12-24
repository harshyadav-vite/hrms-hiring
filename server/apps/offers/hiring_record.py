"""The hiring record (U27 C4): a PDF summary of a hire, made when the application reaches Hired.

Contents (plan "Negotiated salary"): role, dates, test score, panel decision and score, documents
verified, offer reference and the negotiated salary. Because of the last item the record is
**HR admin only** (``hiring_record.view``): the hiring manager, recruiter and panel get 403, the
candidate never sees it, and every read is logged (``offers.hiring_record.viewed``).

The .docx is generated in code with python-docx (AS-19: no template file, no binary committed), so
every value is plain text in a table cell and nothing is interpreted as a merge field. It is
converted with ``core.pdf.docx_to_pdf`` (same sandboxed LibreOffice pipeline as offer letters) and
stored as a ``HiringRecord`` (1:1 with the application). ``generate`` is idempotent: it runs under
the application row lock and a second call finds the record and changes nothing. The negotiated
salary is read from the append-only ``NegotiatedSalary`` chain (the entry nobody supersedes) and
appears in this document only: never in an event, a log, a payload or the letter.
"""

from __future__ import annotations

import io
from decimal import Decimal, InvalidOperation
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone
from docx import Document as WordDocument
from docx.shared import Pt

from apps.applications.kernel import lock_application
from apps.applications.models import Application
from apps.assessments.models import AssessmentResult
from apps.documents.models import DocumentSubmission
from apps.interviews.kernel import latest_decision
from apps.interviews.models import Interview, NegotiatedSalary
from apps.offers.models import HiringRecord, OfferLetter
from core import storage
from core.events import record_event
from core.formatting import fmt_date_long, fmt_inr, fmt_score, fmt_time
from core.pdf import docx_to_pdf

log = structlog.get_logger("hrms.offers")

RECORD_OWNER = "offers.hiring_record"
PDF_MAX_BYTES = 20 * 1024 * 1024
BASIS_LABELS = {
    "per_month": "per month",
    "per_annum": "per annum",
    "ctc_per_annum": "CTC per annum",
}
DASH = "Not recorded"


def record_for(application) -> HiringRecord | None:
    return HiringRecord.objects.filter(application=application).select_related("pdf").first()


def availability(application) -> dict:
    """What the HR admin's applicant card needs: is there a record to open."""
    record = record_for(application)
    if record is None:
        return {"available": False}
    return {
        "available": True,
        "document_id": str(record.pdf_id),
        "generated_at": record.generated_at,
    }


# --- gathering ----------------------------------------------------------------------------------


def _salary_text(application) -> str:
    row = (
        NegotiatedSalary.objects.filter(application=application, superseded_by__isnull=True)
        .order_by("-created_at", "-id")
        .first()
    )
    # AS-238: every read of the negotiated salary is audited. The event says that it was read for
    # the record, never the amount.
    record_event(
        event_type="salary.read_for_hiring_record",
        company=application.company,
        subject=application,
        source="system",
        payload={"application_id": str(application.pk), "found": row is not None},
    )
    if row is None:
        return "No salary was forwarded"
    raw = str(row.amount_enc or "").strip()
    try:
        amount = fmt_inr(Decimal(raw.replace(",", "")))
    except (InvalidOperation, ValueError):
        amount = raw or DASH
    text = f"{amount} {BASIS_LABELS.get(row.basis, row.basis)}"
    note = str(row.note_enc or "").strip()
    return f"{text} ({note})" if note else text


def _test_text(application) -> str:
    result = (
        AssessmentResult.objects.filter(application=application, superseded_by__isnull=True)
        .select_related("assessment")
        .order_by("-created_at", "-id")
        .first()
    )
    if result is None:
        return DASH
    if not result.attended:
        # Test not taken (waived after Present, AS-287); interview attendance is a separate field.
        return "Did not take the test"
    if result.marks is None:
        return DASH
    return f"{fmt_score(result.marks)} out of {fmt_score(result.assessment.max_marks)}"


def _decision_text(application) -> str:
    decision = latest_decision(application.pk)
    if decision is None:
        return DASH
    label = dict(decision.DECISION_CHOICES).get(decision.decision, decision.decision)
    out_of = application.job_post.score_max
    return f"{label}, round {decision.round_no}, score {fmt_score(decision.score)} out of {out_of}"


def _interview_dates(application) -> str:
    rows = Interview.objects.filter(application=application).exclude(state="cancelled")
    parts = [
        f"Round {i.round_no}: {fmt_date_long(i.starts_at)} {fmt_time(i.starts_at)}"
        for i in rows.order_by("round_no", "starts_at")
    ]
    return "; ".join(parts) or DASH


def _documents_text(application) -> list[str]:
    from apps.documents import selectors

    request = selectors.current_request(application.pk)
    if request is None:
        return []
    labels = {
        q.get("id"): q.get("label") or q.get("id")
        for section in (request.snapshot or {}).get("sections") or []
        for q in section.get("items") or []
        if isinstance(q, dict)
    }
    lines = []
    for sub in DocumentSubmission.objects.filter(request=request).order_by("created_at", "id"):
        when = fmt_date_long(sub.verified_at) if sub.verified_at else DASH
        lines.append(
            f"{labels.get(sub.item_id, sub.item_id)}: {sub.state.replace('_', ' ')} ({when})"
        )
    return lines


def collect(application: Application, letter: OfferLetter) -> dict[str, Any]:
    """Every value of the record as plain text. The one place the salary is read."""
    job = application.job_post
    candidate = application.candidate
    locations = ", ".join(sorted(job.locations.values_list("name", flat=True))) or DASH
    return {
        "company": application.company.name,
        "title": "Hiring record",
        "rows": [
            ("Candidate", candidate.full_name),
            ("Application number", application.number),
            ("Role offered", letter.designation),
            ("Job", job.title),
            ("Department", job.department.name),
            ("Location", locations),
            ("Applied on", fmt_date_long(application.submitted_at)),
            ("Interviews", _interview_dates(application)),
            ("Test score", _test_text(application)),
            ("Panel decision", _decision_text(application)),
            ("Offer reference", letter.reference_no),
            ("Offer released on", fmt_date_long(letter.released_at)),
            (
                "Offer accepted on",
                fmt_date_long(letter.responded_at) if letter.responded_at else DASH,
            ),
            ("Date of joining", fmt_date_long(letter.joining_date)),
            ("Negotiated salary (HR admin only)", _salary_text(application)),
        ],
        "documents": _documents_text(application),
    }


# --- building -----------------------------------------------------------------------------------


def build_docx(data: dict[str, Any]) -> bytes:
    """The record as a .docx made in code (python-docx). Values are inserted as plain runs."""
    doc = WordDocument()
    doc.core_properties.title = "Hiring record"
    doc.core_properties.author = data["company"]
    heading = doc.add_heading(data["company"], level=1)
    heading.runs[0].font.size = Pt(16)
    doc.add_heading(data["title"], level=2)
    doc.add_paragraph(
        "Confidential. For the HR admin only: this record includes the negotiated salary."
    )
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for label, value in data["rows"]:
        cells = table.add_row().cells
        cells[0].text = str(label)
        cells[1].text = str(value)
        for run in cells[0].paragraphs[0].runs:
            run.bold = True
    doc.add_heading("Documents verified", level=2)
    if data["documents"]:
        for line in data["documents"]:
            doc.add_paragraph(line, style="List Bullet")
    else:
        doc.add_paragraph(DASH)
    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = f"{data['company']}: hiring record. Confidential."
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def generate(application_id) -> dict:
    """Make the record of a Hired application. Idempotent (1:1): a second run changes nothing."""
    with transaction.atomic():
        application = lock_application(application_id)
        if HiringRecord.objects.filter(application=application).exists():
            return {"generated": 0, "reason": "exists"}
        if application.stage != "hired":
            return {"generated": 0, "reason": "not_hired"}
        letter = (
            OfferLetter.objects.filter(application=application, state="accepted")
            .order_by("-created_at", "-id")
            .first()
        )
        if letter is None:
            return {"generated": 0, "reason": "no_accepted_letter"}
        data = collect(application, letter)
        pdf = docx_to_pdf(build_docx(data))  # LibreOffice under the advisory lock; heavy queue
        document = storage.put_file(
            data=pdf,
            filename=f"hiring-record-{application.number}.pdf",
            allowed={"pdf"},
            max_bytes=PDF_MAX_BYTES,
            owner_type=RECORD_OWNER,
            company=application.company,
            kind="hiring_record",
        )
        record = HiringRecord.objects.create(
            application=application, pdf=document, generated_at=timezone.now()
        )
        storage.attach(
            [document.pk],
            owner_type=RECORD_OWNER,
            owner_id=record.pk,
            company=application.company,
        )
        record_event(
            event_type="offers.hiring_record.generated",
            company=application.company,
            subject=record,
            source="system",
            payload={
                "application_id": str(application.pk),
                "offer_reference": letter.reference_no,
                "documents": len(data["documents"]),
            },
        )
    return {"generated": 1}
