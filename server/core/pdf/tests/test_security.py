"""Regression tests for the U14 security review: every probe that got through is a test here."""

import io
import re
import zipfile

import pytest

from core.errors import ValidationFailed
from core.pdf import check_docx_safe, docx_text
from core.pdf.tests import helpers as h
from core.pdf.tests import sechelpers as s

pytestmark = pytest.mark.django_db

URL_FIELD = ("INCLUDEPIC", 'TURE "http://169.254.169.254/x.png" \\d')


def refuses(docx: bytes, fragment: str = "") -> None:
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(docx)
    assert err.value.code == "DOCX_UNSAFE"
    assert fragment in err.value.detail


def base() -> bytes:
    return h.make_docx(["Hello {{ candidate_name }}"], header="Letterhead", footer="Footer")


# --- H1: a field keyword split across runs, in every kind of part -----------------------------------


def test_split_keyword_in_the_body_is_refused():
    refuses(s.with_body_xml(base(), s.field_paragraph(*URL_FIELD)), "field")


@pytest.mark.parametrize(
    "parts",
    [
        ("INCLUDE", 'TEXT "file:///C:/Windows/win.ini"'),
        ("EMB", "ED Package"),
        ("LI", 'NK Excel.Sheet.12 "a.xlsx" "R1C1"'),
        ("INCLUDEPICTURE ", '"http://x/y.png"'),
        ("  HYPER", 'LINK "http://x"'),
        ("D", "DEAUTO c:\\windows\\system32\\cmd.exe"),
        ("MACRO", 'BUTTON AutoOpen "x"'),
        ("I", "MPORT file.png"),
        ("R", "D other.docx"),
        ("DATA", "BASE \\d x"),
        ("INCLUDE", " other.docx"),
    ],
)
def test_split_keywords_of_every_fetching_field_are_refused(parts):
    refuses(s.with_body_xml(base(), s.field_paragraph(*parts)))


def test_an_unknown_field_is_refused_and_a_page_number_is_not():
    refuses(s.with_body_xml(base(), s.field_paragraph(" SOMETHINGNEW \\x")))
    check_docx_safe(s.with_body_xml(base(), s.field_paragraph(" PAGE ", "\\* MERGEFORMAT")))
    check_docx_safe(s.with_body_xml(base(), s.field_paragraph(" NUM", "PAGES ")))


def test_adjacent_fields_are_not_glued_into_one_word():
    """``PAGE`` then ``LINK ...`` are two fields, so the second is still seen as LINK."""
    two = s.field_paragraph(" PAGE ") + s.field_paragraph(" LINK Excel.Sheet.12 x y")
    refuses(s.with_body_xml(base(), two))


def test_a_nested_field_is_checked_on_its_own():
    nested = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText> IF 1=1 "a" </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText> INCLUDETEXT "x" </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    refuses(s.with_body_xml(base(), nested))


def test_simple_fields_are_checked_too():
    simple = '<w:p><w:fldSimple w:instr=" INCLUDEPICTURE &quot;http://x/y.png&quot; "/></w:p>'
    refuses(s.with_body_xml(base(), simple))


def test_the_check_applies_in_headers_footers_footnotes_endnotes_comments_and_text_boxes():
    split = s.field_paragraph(*URL_FIELD)
    names = s.member_names(base())
    header = next(n for n in names if n.startswith("word/header"))
    footer = next(n for n in names if n.startswith("word/footer"))
    refuses(h.rewrite(base(), replace={header: s.w_part("hdr", split)}))
    refuses(h.rewrite(base(), replace={footer: s.w_part("ftr", split)}))
    for name, root, item in (
        ("word/footnotes.xml", "footnotes", "footnote"),
        ("word/endnotes.xml", "endnotes", "endnote"),
        ("word/comments.xml", "comments", "comment"),
    ):
        docx = s.add_part(
            base(),
            name,
            s.w_part(root, f'<w:{item} w:id="1">{split}</w:{item}>'),
            content_type=f"{s.WML_CT}.{root}+xml",
            rel_type=f"{s.OFFICE_REL}/{root}",
        )
        refuses(docx)
    textbox = (
        "<w:p><w:r><w:pict><v:shape xmlns:v='urn:schemas-microsoft-com:vml'><v:textbox>"
        f"<w:txbxContent>{split}</w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p>"
    )
    refuses(s.with_body_xml(base(), textbox))


# --- H2: the package is judged as a whole, whatever the parts are called ------------------------------


def test_a_header_with_an_unusual_name_is_still_read():
    docx = h.make_docx(["Hi"], header="CTC 12 LPA salary Rs. 50000")
    header = next(n for n in s.member_names(docx) if n.startswith("word/header"))
    renamed = s.rename(docx, header, "word/hdrA.xml")
    check_docx_safe(renamed)
    assert any("CTC" in line for line in docx_text(renamed))


def test_a_decoy_main_part_is_refused():
    """The real letter hidden in ``word/main.dat`` next to a clean decoy ``word/document.xml``."""
    secret = zipfile.ZipFile(io.BytesIO(h.make_docx(["Salary 10 LPA"]))).read("word/document.xml")
    refuses(h.rewrite(base(), add={"word/main.dat": secret}))


def test_a_part_with_an_unexpected_extension_is_refused():
    docx = s.add_part(
        base(), "word/data.dat", b"x", content_type="application/xml", rel_type=f"{s.OFFICE_REL}/x"
    )
    refuses(docx, "unexpected")
    docx = s.add_part(
        base(),
        "word/run.exe",
        b"MZ",
        content_type="application/octet-stream",
        rel_type=f"{s.OFFICE_REL}/x",
    )
    refuses(docx)


def test_a_part_with_an_unknown_content_type_is_refused():
    docx = s.add_part(
        base(), "word/o.xml", b"<a/>", content_type="text/html", rel_type=f"{s.OFFICE_REL}/x"
    )
    refuses(docx)
    docx = s.add_part(
        base(),
        "word/o.xml",
        b"<a/>",
        content_type="application/x-evil",
        rel_type=f"{s.OFFICE_REL}/x",
    )
    refuses(docx, "unknown type")


def test_a_part_nothing_refers_to_is_refused_whatever_it_holds():
    docx = s.add_part(
        base(),
        "word/decoy.xml",
        s.w_part("document", "<w:body><w:p><w:r><w:t>Salary</w:t></w:r></w:p></w:body>"),
        content_type="application/xml",
        referenced=False,
    )
    refuses(docx, "nothing refers to")


def test_a_package_whose_main_part_is_not_word_document_is_refused():
    refuses(s.rename(base(), "word/document.xml", "word/main.xml"))


def test_a_macro_enabled_main_part_is_refused():
    refuses(h.with_macro_content_type_only(base()))


def test_member_names_that_differ_only_by_case_are_refused():
    refuses(h.rewrite(base(), add={"Word/Document.xml": b"<x/>"}), "duplicate")


def test_an_upper_case_extension_is_judged_like_any_other():
    docx = s.add_part(
        base(),
        "word/Notes.XML",
        s.w_part("document", "<w:body/>"),
        content_type="application/xml",
        rel_type=f"{s.OFFICE_REL}/x",
    )
    check_docx_safe(docx)


def test_dtd_and_fields_are_checked_in_parts_with_any_name():
    docx = s.add_part(
        base(),
        "word/anything.xml",
        s.w_part("document", "<w:body>" + s.field_paragraph(*URL_FIELD) + "</w:body>"),
        content_type="application/xml",
        rel_type=f"{s.OFFICE_REL}/x",
    )
    refuses(docx)
    docx = s.add_part(
        base(),
        "word/anything.xml",
        b'<!DOCTYPE a [<!ENTITY e "x">]><a/>',
        content_type="application/xml",
        rel_type=f"{s.OFFICE_REL}/x",
    )
    refuses(docx, "entity")


def test_a_url_in_any_attribute_is_refused_but_schema_urls_are_not():
    vml = (
        "xmlns:v='urn:schemas-microsoft-com:vml' xmlns:o='urn:schemas-microsoft-com:office:office'"
    )
    link = (
        f"<w:p><w:r><w:pict><v:shape {vml}><v:imagedata "
        'o:href="http://169.254.169.254/x.png"/></v:shape></w:pict></w:r></w:p>'
    )
    refuses(s.with_body_xml(base(), link), "outside itself")
    unc = f"<w:p><w:r><w:pict><v:shape {vml} href='\\\\server\\share\\x.png'/></w:pict></w:r></w:p>"
    refuses(s.with_body_xml(base(), unc))
    schema = (
        '<w:p><w:r><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"/>'
        "</a:graphic></w:r></w:p>"
    )
    check_docx_safe(s.with_body_xml(base(), schema))


# --- M4: DOCTYPE hidden by the encoding -----------------------------------------------------------------


def test_a_utf16_document_with_a_doctype_is_refused():
    def u16(data: bytes) -> bytes:
        text = data.decode("utf-8").replace('encoding="UTF-8"', 'encoding="UTF-16"')
        text = text.replace(
            "<w:document", '<!DOCTYPE x [<!ENTITY e "INCLUDEPICTURE">]><w:document', 1
        )
        return text.encode("utf-16")

    refuses(h.rewrite(base(), edit={h.DOCUMENT: u16}), "UTF-8")


def test_a_part_declaring_another_encoding_is_refused():
    def latin(data: bytes) -> bytes:
        return re.sub(rb"encoding=.UTF-8.", b'encoding="ISO-8859-1"', data, count=1)

    refuses(h.rewrite(base(), edit={h.DOCUMENT: latin}), "UTF-8")


def test_a_part_that_is_not_valid_utf8_is_refused():
    refuses(h.rewrite(base(), edit={h.DOCUMENT: lambda d: d + b"\xff\xfe"}))


def test_a_doctype_after_a_comment_or_with_odd_spacing_is_refused():
    def tamper(data: bytes) -> bytes:
        return data.replace(
            b"<w:document", b"<!-- c --><!  DOCTYPE x [<!ENTITY e 'y'>]><w:document", 1
        )

    refuses(h.rewrite(base(), edit={h.DOCUMENT: tamper}))


def test_a_clean_package_made_by_python_docx_still_passes():
    check_docx_safe(base())
    check_docx_safe(h.make_docx(["a"], table=[["b"]], title="t"))
