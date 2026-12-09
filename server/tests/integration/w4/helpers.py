"""Helpers for the W4 integration tests (U30): the interview day, scores, printing, offers and the
hiring record, driven over HTTP. Staff calls use ``api(user)``; the candidate uses an anonymous
browser holding the trusted-device cookie and the status token in the path."""

from __future__ import annotations

import datetime as dt
import io
from dataclasses import dataclass
from types import SimpleNamespace

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from pypdf import PdfWriter

from apps.applications.factories import ApplicationFactory
from apps.applications.kernel import rotate_status_token
from apps.applications.pipeline import build_full_pipeline
from apps.assessments.factories import AssessmentFileFactory, make_document
from apps.assessments.models import AssessmentResult
from apps.candidates import access
from apps.companies.models import SenderAddress
from apps.documents.models import DocumentSubmission
from apps.interviews.factories import InterviewBatchFactory, InterviewFactory
from apps.offers import services as offer_services
from apps.offers.models import JobOfferTemplate, OfferTemplate
from core import storage
from core.pdf import docx_fields, docx_text
from core.pdf.tests.helpers import make_docx
from core.sequences import ist_today
from core.testing.clients import anonymous_client

AMOUNT = 987654  # the negotiated salary: distinctive, scanned for by the sweeps
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
CANDIDATE_DOB = "1990-05-17"
NAME_A = "Asha Rao"
NAME_B = "Vikram Shah"
LETTER = [
    "Reference: {{ reference_no }}",
    "Date: {{ offer_date }}",
    "Dear {{ candidate_name }},",
    "We offer you the position of {{ designation }} in {{ department }} at {{ location }}.",
    "Please join on {{ joining_date }} and accept by {{ accept_by }}.",
    "{{ signatory_name }}",
    "{{ signatory_title }}",
    "{{ company_name }}, {{ company_address }}",
]


@dataclass
class World:
    p: SimpleNamespace  # build_full_pipeline namespace (job, panel, hr, hiring_manager, ...)
    company: object
    job: object
    hr: object
    hm: object
    recruiter: object
    panel_a: object
    panel_b: object
    sender: SenderAddress
    template: OfferTemplate
    batch: object
    a: object  # Application of Asha Rao (present, goes on)
    b: object  # Application of Vikram Shah (absent on the day)
    iv_a: object
    iv_b: object


# --- building the world ----------------------------------------------------------------------------


def fake_convert(data: bytes) -> bytes:
    """A small real PDF whose page text is the .docx text (stands in for LibreOffice)."""
    return text_pdf(docx_text(data))


def text_pdf(lines: list[str]) -> bytes:
    safe = [
        line.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .encode("latin-1", "replace")
        .decode("latin-1")
        for line in lines
    ]
    content = "BT /F1 10 Tf 12 TL 20 780 Td " + " T* ".join(f"({t}) Tj" for t in safe) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    )
    return out.getvalue()


def pdf_with_pages(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def make_letter_template(company, *, lines=LETTER, passed=True, name="Standard") -> OfferTemplate:
    data = make_docx(lines)
    document = storage.put_file(
        data=data,
        filename="t.docx",
        allowed={"docx"},
        max_bytes=storage.ZIP_MAX_UNCOMPRESSED,
        owner_type=offer_services.TEMPLATE_OWNER,
        company=company,
    )
    return OfferTemplate.objects.create(
        company=company,
        name=name,
        version=1,
        document=document,
        merge_fields=sorted(docx_fields(data)),
        salary_check_passed=passed,
    )


def checklist_schema() -> dict:
    """A checklist the engine accepts: PAN file and date of birth (the shared factory's ids are too
    short for the validator, so the documents tests build theirs the same way)."""
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [
            {
                "id": "sidentity",
                "title": "Identity",
                "items": [
                    {
                        "id": "qpancard",
                        "type": "file",
                        "label": "PAN card",
                        "required": True,
                        "pii": "pii",
                        "validation": {"accept": ["pdf", "jpg"], "maxSizeMb": 1},
                    },
                    {
                        "id": "qbirthdate",
                        "type": "date",
                        "label": "Date of birth",
                        "required": True,
                        "pii": "pii",
                    },
                ],
            }
        ],
    }


def build_world(company) -> World:
    p = build_full_pipeline("applied", company=company)
    p.checklist.schema = checklist_schema()
    p.checklist.save()
    job = p.job
    job.openings = 1
    job.save(update_fields=["openings", "updated_at"])
    AssessmentFileFactory(assessment=p.assessment, label="Set A")
    template = make_letter_template(company)
    JobOfferTemplate.objects.create(job_post=job, template=template)
    sender = SenderAddress.objects.create(
        company=company, from_name="HR Team", from_email="hr@vdtc.co.in", is_default=True
    )
    batch = InterviewBatchFactory(job_post=job, round_no=1)
    start = timezone.now() + dt.timedelta(days=5)
    a = ApplicationFactory(
        job_post=job, stage="interview", form_version=p.form_version, candidate__full_name=NAME_A
    )
    b = ApplicationFactory(
        job_post=job, stage="interview", form_version=p.form_version, candidate__full_name=NAME_B
    )
    iv_a = InterviewFactory(application=a, batch=batch, starts_at=start, state="scheduled")
    iv_b = InterviewFactory(
        application=b, batch=batch, starts_at=start + dt.timedelta(minutes=30), state="scheduled"
    )
    return World(
        p=p,
        company=company,
        job=job,
        hr=p.hr,
        hm=p.hiring_manager,
        recruiter=p.recruiter,
        panel_a=p.panel[0],
        panel_b=p.panel[1],
        sender=sender,
        template=template,
        batch=batch,
        a=a,
        b=b,
        iv_a=iv_a,
        iv_b=iv_b,
    )


# --- URLs and response checks -----------------------------------------------------------------------


def base(company) -> str:
    return f"/api/v1/c/{company.slug}"


def ok(resp, status: int = 200):
    assert resp.status_code == status, f"{resp.status_code}: {resp.content[:400]!r}"
    return resp.json()


def inputs(w: World, **over) -> dict:
    today = ist_today()
    body = {
        "designation": "Audit Associate",
        "joiningDate": (today + dt.timedelta(days=30)).isoformat(),
        "acceptBy": (today + dt.timedelta(days=7)).isoformat(),
        "senderId": str(w.sender.pk),
    }
    body.update(over)
    return body


# --- staff steps (api(user)) -----------------------------------------------------------------------


def mark_attendance(api, w: World, iv, value: str):
    return api(w.recruiter).post(
        f"{base(w.company)}/interviews/{iv.pk}/attendance", {"attendance": value}, format="json"
    )


def enter_scores(api, w: World, rows: list[dict], user=None):
    url = f"{base(w.company)}/interview-batches/{w.batch.pk}/assessment-results"
    return api(user or w.hm).put(url, {"rows": rows}, format="json")


def score_row(app, **extra) -> dict:
    return {
        "applicationId": str(app.pk),
        "attended": True,
        "marks": 32.5,
        "setLabel": "Set A",
        "remark": "",
        **extra,
    }


def decide(api, w: World, iv, user, **over):
    body = {
        "decision": "qualified",
        "score": 8.0,
        "panelPresentIds": [str(w.panel_a.pk), str(w.panel_b.pk)],
        "note": "Strong on audit procedure.",
        **over,
    }
    return api(user).post(f"{base(w.company)}/interviews/{iv.pk}/decision", body, format="json")


def forward_salary(api, w: World, iv, user=None, amount: int = AMOUNT, **over):
    body = {
        "amount": amount,
        "basis": "per_annum",
        "note": "Includes the travel allowance zq81",
        **over,
    }
    return api(user or w.panel_a).post(
        f"{base(w.company)}/interviews/{iv.pk}/negotiated-salary", body, format="json"
    )


def request_documents(api, w: World, app=None):
    app = app or w.a
    return api(w.hm).post(
        f"{base(w.company)}/applications/{app.pk}/document-requests",
        {"senderId": str(w.sender.pk)},
        format="json",
    )


def verify_all(api, w: World, app=None):
    app = app or w.a
    results = []
    for sub in DocumentSubmission.objects.filter(request__application=app).order_by("item_id"):
        results.append(
            api(w.hm).post(
                f"{base(w.company)}/document-submissions/{sub.pk}/verify", {}, format="json"
            )
        )
    return results


def preview(api, w: World, **over):
    return api(w.hm).post(
        f"{base(w.company)}/applications/{w.a.pk}/offer-letter/preview",
        inputs(w, **over),
        format="json",
    )


def release(api, w: World, preview_id: str):
    return api(w.hm).post(
        f"{base(w.company)}/applications/{w.a.pk}/offer-letter/release",
        {"previewId": preview_id},
        format="json",
    )


def withdraw(api, w: World, letter_id: str, reason: str = "Role put on hold"):
    return api(w.hm).post(
        f"{base(w.company)}/offer-letters/{letter_id}/withdraw", {"reason": reason}, format="json"
    )


# --- candidate steps (anonymous browser) -----------------------------------------------------------


def candidate_token(app) -> str:
    """Issue the status link token (as the release mail carries it) and trust the device."""
    with transaction.atomic():
        return rotate_status_token(app)


def candidate_browser(app, token: str):
    browser = anonymous_client()
    browser.cookies[access.DEVICE_COOKIE] = access.issue_device(app.candidate.email_hash)
    return browser


def candidate_public(token: str) -> str:
    return f"/api/v1/public/applications/{token}"


def candidate_fills_documents(browser, token: str):
    """PAN file, date of birth value, then submit. Returns the three responses."""
    url = candidate_public(token)
    upload = browser.post(
        f"{url}/documents/uploads",
        {
            "itemId": "qpancard",
            "file": SimpleUploadedFile("pan.pdf", PDF, content_type="application/pdf"),
        },
        format="multipart",
    )
    value = browser.post(
        f"{url}/documents/items/qbirthdate/value", {"value": CANDIDATE_DOB}, format="json"
    )
    submit = browser.post(f"{url}/documents/submit", {}, format="json")
    return upload, value, submit


def candidate_accepts(browser, token: str, name: str, **over):
    body = {"accept": True, "fullName": name, **over}
    return browser.post(f"{candidate_public(token)}/offer/accept", body, format="json")


# --- resumes for the print tests ----------------------------------------------------------------


def attach_resume(app, pages: int):
    """A resume of ``pages`` pages on the application (the answer the print sheets merge)."""
    from apps.applications.models import Answer

    doc = make_document(
        app.company,
        owner_type="application.resume",
        name="cv.pdf",
        data=pdf_with_pages(pages),
    )
    doc.owner_id = app.pk
    doc.save()
    row = Answer(application=app, question_id="qresume")
    row.set_value(
        [{"documentId": str(doc.pk), "filename": "cv.pdf", "sizeBytes": doc.size_bytes}],
        sensitive=False,
    )
    row.save()
    return doc


def scores_of(app):
    return list(AssessmentResult.objects.filter(application=app).order_by("created_at"))


def run_to_hired(api, w: World, on_commit) -> SimpleNamespace:
    """The whole chain over HTTP: attendance, one score, the panel decision, the salary forward, the
    request, the candidate's upload, verification, preview, release, and the accept (its on-commit
    jobs run). Returns the candidate's token and browser, the preview and the released letter."""
    ok(mark_attendance(api, w, w.iv_a, "present"))
    ok(mark_attendance(api, w, w.iv_b, "absent"))
    ok(enter_scores(api, w, [score_row(w.a)]))
    ok(decide(api, w, w.iv_a, w.panel_a), 201)
    ok(forward_salary(api, w, w.iv_a), 201)
    ok(request_documents(api, w), 201)
    token = candidate_token(w.a)
    browser = candidate_browser(w.a, token)
    candidate_fills_documents(browser, token)
    for response in verify_all(api, w):
        ok(response)
    pv = ok(preview(api, w), 201)
    rel = ok(release(api, w, pv["previewId"]), 201)
    with on_commit():
        ok(candidate_accepts(browser, token, NAME_A))
    return SimpleNamespace(token=token, browser=browser, preview=pv, release=rel)
