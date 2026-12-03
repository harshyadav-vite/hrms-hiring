"""Regression tests for the U14 security review (M5): disguised salary wording, in text and in docx."""

import pytest

from apps.offers.salary_words import find_salary_lines, salary_terms
from core.pdf import check_docx_safe, docx_text
from core.pdf.tests import helpers as h
from core.pdf.tests import sechelpers as s

pytestmark = pytest.mark.django_db

DISGUISED = [
    "S‎alary",  # left-to-right mark
    "S‏a‏lary",  # right-to-left marks
    "C⁦TC⁩",  # bidi isolates
    "sаlary",  # Cyrillic a
    "SАLARY",  # Cyrillic capital A
    "salаry",
    "СTC",  # Cyrillic Es
    "CТC",  # Cyrillic Te
]
SPACED = [
    "S A L A R Y",
    "s a l a r y",
    "C T C",
    "L P A",
    "sal-ary",
    "sal- ary",
    "s.a.l.a.r.y",
    "st_ipend",
]
EDGE = [
    "Rs 50,000",
    "Rs 50,000",
    "Ｒｓ 50000",
    "INR 5000",
    "S\U000e0041alary",  # an invisible tag character inside the word
    "Saĺary",  # combining accent
    "S­alary",
    "sal⁠ary",
]


@pytest.mark.parametrize("text", [*DISGUISED, *SPACED, *EDGE])
def test_disguised_wording_is_found(text):
    assert salary_terms(text), ascii(text)
    assert find_salary_lines(["Fine", text]) != []


@pytest.mark.parametrize(
    "text",
    [
        "S. Alary Kumar",  # a person, not the word
        "Dr. P. A. Singh",
        "A B C Ltd",
        "Mr. L. Pa Tel",
        "e-mail us",
        "co-ordinator",
        "Σalary-less",  # Greek capital sigma is not an S look-alike here
    ],
)
def test_ordinary_text_is_not_flagged_by_the_second_reading(text):
    assert salary_terms(text) == [], ascii(text)


# --- in the document ---------------------------------------------------------------------------------


def lines_of(docx: bytes) -> list[str]:
    check_docx_safe(docx)
    return find_salary_lines(docx_text(docx))


def base() -> bytes:
    return h.make_docx(["Hello {{ candidate_name }}"])


def test_a_symbol_character_for_the_rupee_sign_is_found():
    docx = s.with_body_xml(
        base(), '<w:p><w:r><w:sym w:font="Arial" w:char="20B9"/><w:t>50000</w:t></w:r></w:p>'
    )
    assert lines_of(docx) == ["₹50000"]


def test_a_symbol_font_character_in_the_private_use_area_is_read_both_ways():
    docx = s.with_body_xml(
        base(), '<w:p><w:r><w:sym w:font="Symbol" w:char="F053"/><w:t>alary</w:t></w:r></w:p>'
    )
    assert lines_of(docx)  # U+F053 is "S" in the Symbol font mapping


def test_wordart_text_is_found():
    wordart = (
        "<w:p><w:r><w:pict><v:shape xmlns:v='urn:schemas-microsoft-com:vml'>"
        "<v:textpath string='CTC 12 LPA'/></v:shape></w:pict></w:r></w:p>"
    )
    assert lines_of(s.with_body_xml(base(), wordart)) == ["CTC 12 LPA"]


def test_a_drawingml_text_box_is_found():
    ns = (
        "xmlns:a='http://schemas.openxmlformats.org/drawingml/2006/main' "
        "xmlns:wps='http://schemas.microsoft.com/office/word/2010/wordprocessingShape'"
    )
    box = (
        f"<w:p><w:r><wps:wsp {ns}><wps:txbx><a:p><a:r><a:t>Gross pay 5 lakh</a:t></a:r></a:p>"
        "</wps:txbx></wps:wsp></w:r></w:p>"
    )
    assert lines_of(s.with_body_xml(base(), box)) == ["Gross pay 5 lakh"]


def test_a_diagram_part_is_read():
    dgm = s.w_part("document", "<w:body/>").replace(
        b"</w:document>",
        b"<a:p xmlns:a='http://schemas.openxmlformats.org/drawingml/2006/main'>"
        b"<a:r><a:t>Annual CTC</a:t></a:r></a:p></w:document>",
    )
    docx = s.add_part(
        base(),
        "word/diagrams/data1.xml",
        dgm,
        content_type="application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml",
        rel_type=f"{s.OFFICE_REL}/diagramData",
    )
    assert lines_of(docx) == ["Annual CTC"]


def test_a_chart_value_outside_any_paragraph_is_read():
    chart = (
        b"<?xml version='1.0' encoding='UTF-8'?>"
        b"<c:chartSpace xmlns:c='http://schemas.openxmlformats.org/drawingml/2006/chart'>"
        b"<c:v>Gross salary</c:v></c:chartSpace>"
    )
    docx = s.add_part(
        base(),
        "word/charts/chart1.xml",
        chart,
        content_type="application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
        rel_type=f"{s.OFFICE_REL}/chart",
    )
    assert lines_of(docx) == ["Gross salary"]


def test_comments_footnotes_endnotes_and_renamed_headers_are_read():
    para = "<w:p><w:r><w:t>Stipend: Rs. 5000</w:t></w:r></w:p>"
    for name, root, item in (
        ("word/footnotes.xml", "footnotes", "footnote"),
        ("word/endnotes.xml", "endnotes", "endnote"),
        ("word/comments.xml", "comments", "comment"),
    ):
        docx = s.add_part(
            base(),
            name,
            s.w_part(root, f'<w:{item} w:id="1">{para}</w:{item}>'),
            content_type=f"{s.WML_CT}.{root}+xml",
            rel_type=f"{s.OFFICE_REL}/{root}",
        )
        assert lines_of(docx) == ["Stipend: Rs. 5000"], name
    docx = h.make_docx(["Hi"], header="Take-home Rs. 5000")
    header = next(n for n in s.member_names(docx) if n.startswith("word/header"))
    assert lines_of(s.rename(docx, header, "word/hdrA.xml")) == ["Take-home Rs. 5000"]


def test_field_instruction_text_that_would_display_is_read():
    quote = s.field_paragraph(' QUOTE "Salary ', '12 LPA" ')
    assert lines_of(s.with_body_xml(base(), quote))


def test_a_clean_letter_has_no_salary_lines():
    clean = h.make_docx(["Dear {{ candidate_name }},", "Welcome."], header="Letterhead")
    assert lines_of(clean) == []
