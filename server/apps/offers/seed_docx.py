"""The DRAFT placeholder offer letter drafted for each company (decision I03).

Generated with python-docx. It carries a visible "DRAFT" heading, every merge field, and no
salary wording, so it passes the same checks as an uploaded template. HR replaces it with the real
letter ("replace before use").
"""

from __future__ import annotations

import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

DRAFT_NAME = "Offer letter (DRAFT)"
DRAFT_HEADING = "DRAFT — replace before use"


def build_draft_docx() -> bytes:
    doc = Document()
    doc.core_properties.title = "Offer letter (DRAFT)"
    doc.core_properties.author = "HRMS"
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)

    banner = doc.add_paragraph()
    banner.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = banner.add_run(DRAFT_HEADING)
    run.bold = True
    run.font.size = Pt(14)
    run.font.color.rgb = RGBColor(0xB0, 0x20, 0x20)

    head = doc.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    name = head.add_run("{{ company_name }}")
    name.bold = True
    name.font.size = Pt(16)
    address = doc.add_paragraph("{{ company_address }}")
    address.alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_paragraph()
    doc.add_paragraph("Ref: {{ reference_no }}")
    doc.add_paragraph("Date: {{ offer_date }}")
    doc.add_paragraph()
    doc.add_paragraph("To,")
    doc.add_paragraph("{{ candidate_name }}")
    doc.add_paragraph()
    subject = doc.add_paragraph()
    subject.add_run("Subject: Offer of employment — {{ designation }}").bold = True
    doc.add_paragraph()
    doc.add_paragraph("Dear {{ candidate_name }},")
    doc.add_paragraph(
        "We are pleased to offer you the position of {{ designation }} in the "
        "{{ department }} department of {{ company_name }}, based at {{ location }}."
    )
    doc.add_paragraph(
        "Your date of joining will be {{ joining_date }}. Please confirm your acceptance of this "
        "offer on or before {{ accept_by }}; after that date the offer lapses."
    )
    doc.add_paragraph(
        "The other terms and conditions of your employment will be as explained to you and as "
        "set out in our service policies."
    )
    doc.add_paragraph("We look forward to welcoming you to the team.")
    doc.add_paragraph()
    doc.add_paragraph("Yours sincerely,")
    doc.add_paragraph()
    doc.add_paragraph("{{ signatory_name }}")
    doc.add_paragraph("{{ signatory_title }}")
    doc.add_paragraph("{{ company_name }}")

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
