"""The U27 world: a published job whose candidate is in Documents with every document verified, a
real .docx template chosen for the job, and the LibreOffice conversion replaced by a fake that
writes the filled letter's text into a tiny PDF (so the PDF-text salary check is exercised too).
Tests marked ``libreoffice`` use the real converter."""

from __future__ import annotations

import datetime as dt
import io
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.companies.models import SenderAddress
from apps.documents.models import DocumentRequest
from apps.offers import letters, services
from apps.offers.models import JobOfferTemplate, OfferTemplate
from core import storage
from core.pdf import docx_fields, docx_text
from core.pdf.tests.helpers import make_docx
from core.sequences import ist_today

BASE = "/api/v1/c/vdtc"
LINK = "https://careers.test/status/u27-token"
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


def text_pdf(lines: list[str]) -> bytes:
    """A small valid PDF whose page text is ``lines`` (one per line)."""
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


def make_template(company, *, name="Standard", lines=None, passed=True, **kw) -> OfferTemplate:
    data = make_docx(lines or LETTER)
    document = storage.put_file(
        data=data,
        filename="t.docx",
        allowed={"docx"},
        max_bytes=storage.ZIP_MAX_UNCOMPRESSED,
        owner_type=services.TEMPLATE_OWNER,
        company=company,
    )
    return OfferTemplate.objects.create(
        company=company,
        name=name,
        version=kw.pop("version", 1),
        document=document,
        merge_fields=sorted(docx_fields(data)),
        salary_check_passed=passed,
        **kw,
    )


@pytest.fixture
def converted(monkeypatch):
    """Replace LibreOffice. ``converted.docx`` lists every .docx it was given; ``converted.extra``
    lines are added to the PDF text (a way to make the final PDF mention pay)."""
    state = SimpleNamespace(docx=[], extra=[], calls=0)

    def convert(data, **kwargs):
        state.docx.append(data)
        state.calls += 1
        return text_pdf([*docx_text(data), *state.extra])

    monkeypatch.setattr(letters, "docx_to_pdf", convert)
    return state


@pytest.fixture(autouse=True)
def fixed_status_link(monkeypatch):
    from apps.candidates import status_links

    monkeypatch.setattr(status_links, "status_link_for", lambda application: LINK)


@pytest.fixture(autouse=True)
def restore_uuid7_clock():
    from core import ids

    saved = (ids._last_ms, ids._counter)
    yield
    ids._last_ms, ids._counter = saved


@pytest.fixture
def w(company, full_pipeline):
    """``w.app`` is in Documents with the request verified; ``w.hm`` may release."""
    p = full_pipeline("documents", company=company)
    DocumentRequest.objects.filter(pk=p.document_request.pk).update(
        state="verified", verified_at=timezone.now()
    )
    template = make_template(company)
    JobOfferTemplate.objects.create(job_post=p.job, template=template)
    sender = SenderAddress.objects.create(
        company=company, from_name="HR Team", from_email="hr@vdtc.co.in", is_default=True
    )
    return SimpleNamespace(
        p=p,
        company=company,
        app=p.application,
        job=p.job,
        hm=p.hiring_manager,
        hr=p.hr,
        recruiter=p.recruiter,
        template=template,
        sender=sender,
        candidate=p.candidate,
    )


def inputs(w, **over) -> dict:
    today = ist_today()
    body = {
        "designation": "Audit Associate",
        "joiningDate": (today + dt.timedelta(days=30)).isoformat(),
        "acceptBy": (today + dt.timedelta(days=7)).isoformat(),
        "senderId": str(w.sender.pk),
    }
    body.update(over)
    return body


def url(w, tail: str) -> str:
    return f"{BASE}/applications/{w.app.pk}/{tail}"


def preview(api, w, user=None, **over):
    return api(user or w.hm).post(url(w, "offer-letter/preview"), inputs(w, **over), format="json")


def release(api, w, preview_id, user=None):
    return api(user or w.hm).post(
        url(w, "offer-letter/release"), {"previewId": preview_id}, format="json"
    )


def previewed_and_released(api, w, **over):
    pv = preview(api, w, **over)
    assert pv.status_code == 201, pv.content
    rel = release(api, w, pv.json()["previewId"])
    assert rel.status_code == 201, rel.content
    return pv.json(), rel.json()
