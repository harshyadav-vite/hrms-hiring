import io

import pytest
from pypdf import PdfReader, PdfWriter

from core.errors import ValidationFailed
from core.pdf import merge_pdfs, pdf_text
from core.pdf.pdf_tools import to_latin1

pytestmark = pytest.mark.django_db  # the session fixtures need the test database


def make_pdf(pages: int = 1, *, rotate: int = 0, text: str = "Body") -> bytes:
    """A PDF with real text on each page, made with pypdf only."""
    from pypdf.generic import (
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
        NumberObject,
    )

    writer = PdfWriter()
    for number in range(1, pages + 1):
        page = writer.add_blank_page(width=595, height=842)
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 700 Td ({text} {number}) Tj ET".encode())
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        page[NameObject("/Contents")] = writer._add_object(stream)
        if rotate:
            page[NameObject("/Rotate")] = NumberObject(rotate)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_merge_keeps_order_and_page_count():
    merged = merge_pdfs([make_pdf(2, text="A"), make_pdf(1, text="B")])
    pages = pdf_text(merged)
    assert len(pages) == 3
    assert "A 1" in pages[0] and "A 2" in pages[1] and "B 1" in pages[2]


def test_footer_is_stamped_on_every_page_and_body_text_survives():
    merged = merge_pdfs(
        [make_pdf(2, text="First"), make_pdf(1, text="Second")],
        footer="Hiring packet - page {page} of {pages}",
    )
    pages = pdf_text(merged)
    assert len(pages) == 3
    for number, text in enumerate(pages, start=1):
        assert f"Hiring packet - page {number} of 3" in text
    assert "First 1" in pages[0] and "Second 1" in pages[2]


def test_footer_on_a_rotated_page_and_on_a_page_with_no_resources():
    merged = merge_pdfs([make_pdf(1, rotate=90)], footer="Confidential")
    assert "Confidential" in pdf_text(merged)[0]
    blank = PdfWriter()
    blank.add_blank_page(width=300, height=300)
    buffer = io.BytesIO()
    blank.write(buffer)
    assert "Confidential" in pdf_text(merge_pdfs([buffer.getvalue()], footer="Confidential"))[0]


def test_footer_escapes_pdf_string_characters():
    merged = merge_pdfs([make_pdf()], footer=r"a (b) \ c")
    assert r"a (b) \ c" in pdf_text(merged)[0]


def test_footer_transliterates_beyond_latin1():
    assert to_latin1("Rs ₹ 5 — café “q” न") == 'Rs Rs  5 - café "q" ?'
    merged = merge_pdfs([make_pdf()], footer="Printed — न café")
    assert "caf" in pdf_text(merged)[0]


def test_merge_without_footer_adds_no_text():
    assert pdf_text(merge_pdfs([make_pdf(1, text="Only")])) == ["Only 1"]


@pytest.mark.parametrize("parts", [[], [b"nope"], [b""]])
def test_merge_refuses_nothing_or_junk(parts):
    with pytest.raises(ValidationFailed):
        merge_pdfs(parts)


def test_merge_names_the_bad_part():
    with pytest.raises(ValidationFailed) as err:
        merge_pdfs([make_pdf(), b"%PDF-1.4 broken"])
    assert "Document 2" in err.value.detail


def test_merge_refuses_encrypted_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret")
    out = io.BytesIO()
    writer.write(out)
    with pytest.raises(ValidationFailed):
        merge_pdfs([out.getvalue()])


def test_result_is_a_readable_pdf():
    reader = PdfReader(io.BytesIO(merge_pdfs([make_pdf(1)], footer="x")))
    assert len(reader.pages) == 1


def test_pdf_text_of_junk_is_a_clean_error():
    with pytest.raises(ValidationFailed):
        pdf_text(b"junk")
