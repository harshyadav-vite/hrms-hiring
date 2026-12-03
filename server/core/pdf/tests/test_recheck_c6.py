"""Regression tests for the U14 security re-check (checkpoint C6): document properties, relationship
targets and property-printing fields. Every case here passed the checks before the fix."""

import io

import pytest
from docx import Document

from core.errors import ValidationFailed
from core.pdf import check_docx_safe, docx_text
from core.pdf.docx_tools import _outside_target
from core.pdf.tests import helpers as h
from core.pdf.tests import sechelpers as s

pytestmark = pytest.mark.django_db

IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
CUSTOM_PROPS_CT = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
EXTENDED_PROPS_CT = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
NS_CP = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
NS_VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
NS_EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
VML = "xmlns:v='urn:schemas-microsoft-com:vml' xmlns:o='urn:schemas-microsoft-com:office:office'"


def refuses(docx: bytes, fragment: str = "") -> None:
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(docx)
    assert err.value.code == "DOCX_UNSAFE"
    assert fragment in err.value.detail


def base() -> bytes:
    return h.make_docx(["Hello {{ candidate_name }}"])


def with_package_part(docx: bytes, name: str, xml: str, content_type: str, rel_type: str) -> bytes:
    """A part referenced from the package relationships (like docProps/custom.xml)."""

    def types(data: bytes) -> bytes:
        override = f'<Override PartName="/{name}" ContentType="{content_type}"/>'.encode()
        return data.replace(b"</Types>", override + b"</Types>")

    def rels(data: bytes) -> bytes:
        rel = f'<Relationship Id="rIdP9" Type="{rel_type}" Target="{name}"/>'.encode()
        return data.replace(b"</Relationships>", rel + b"</Relationships>")

    return h.rewrite(
        docx, add={name: xml.encode()}, edit={h.CONTENT_TYPES: types, "_rels/.rels": rels}
    )


def with_custom_property(docx: bytes, value: str) -> bytes:
    xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="{NS_CP}" '
        f'xmlns:vt="{NS_VT}"><property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" '
        f'name="Pay"><vt:lpwstr>{value}</vt:lpwstr></property></Properties>'
    )
    return with_package_part(
        docx, "docProps/custom.xml", xml, CUSTOM_PROPS_CT, f"{s.OFFICE_REL}/custom-properties"
    )


def with_extended_property(docx: bytes, value: str) -> bytes:
    xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="{NS_EP}">'
        f"<Company>{value}</Company></Properties>"
    )
    return with_package_part(
        docx, "docProps/app2.xml", xml, EXTENDED_PROPS_CT, f"{s.OFFICE_REL}/extended-properties"
    )


def with_core(docx: bytes, **props: str) -> bytes:
    """Set core properties through python-docx's own writer."""
    doc = Document(io.BytesIO(docx))
    for key, value in props.items():
        setattr(doc.core_properties, key, value)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# --- 1. document properties ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "prop", ["title", "subject", "author", "keywords", "comments", "category", "last_modified_by"]
)
def test_core_property_values_are_part_of_the_checked_text(prop):
    docx = with_core(base(), **{prop: "CTC 12 LPA"})
    assert "CTC 12 LPA" in docx_text(docx)


def test_property_text_can_be_left_out_and_is_in_by_default():
    docx = with_core(base(), title="CTC 12 LPA")
    assert docx_text(docx, include_properties=False) == ["Hello {{ candidate_name }}"]
    assert docx_text(docx)[0] == "Hello {{ candidate_name }}"
    assert "CTC 12 LPA" in docx_text(docx)


def test_custom_and_extended_property_values_are_part_of_the_checked_text():
    assert "CTC 12 LPA" in docx_text(with_custom_property(base(), "CTC 12 LPA"))
    assert "Salary 50000" in docx_text(with_extended_property(base(), "Salary 50000"))


@pytest.mark.parametrize(
    "instruction",
    [
        " TITLE ",
        " SUBJECT ",
        " AUTHOR ",
        " KEYWORDS ",
        " COMMENTS ",
        ' DOCPROPERTY "Pay" ',
        " docproperty Title ",
        " INFO Title ",
        " LASTSAVEDBY ",
        " TITLE \\* Upper ",
    ],
)
def test_fields_that_print_a_document_property_are_refused(instruction):
    refuses(h.with_field(with_core(base(), title="CTC 12 LPA"), instruction), "document property")
    refuses(h.with_field(base(), instruction, split=True), "document property")


def test_a_property_field_in_a_header_or_as_a_simple_field_is_refused():
    docx = s.add_part(
        base(),
        "word/header9.xml",
        s.w_part("hdr", s.field_paragraph(" SUB", "JECT ")),
        content_type=f"{s.WML_CT}.header+xml",
        rel_type=f"{s.OFFICE_REL}/header",
    )
    refuses(docx, "document property")
    simple = '<w:p><w:fldSimple w:instr=" TITLE "><w:r><w:t>x</w:t></w:r></w:fldSimple></w:p>'
    refuses(s.with_body_xml(base(), simple), "document property")


def test_a_data_bound_content_control_is_refused():
    sdt = (
        "<w:sdt><w:sdtPr><w:dataBinding "
        'w:prefixMappings="xmlns:ns0=\'http://schemas.openxmlformats.org/package/2006/metadata/'
        "core-properties'\" "
        'w:xpath="/ns0:coreProperties[1]/ns0:title[1]" '
        'w:storeItemID="{6C3C8BC8-F283-45AE-878A-BAB7291924A1}"/></w:sdtPr>'
        "<w:sdtContent><w:p><w:r><w:t>Offer</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    )
    refuses(s.with_body_xml(base(), sdt), "embedded object or linked content")


def test_page_number_and_date_fields_are_still_fine():
    for instruction in (" PAGE ", " NUMPAGES ", ' DATE \\@ "dd-MM-yyyy" ', " FILENAME "):
        check_docx_safe(h.with_field(base(), instruction))


# --- 2. relationship targets ------------------------------------------------------------------------


def rel(target: str, mode: str = "") -> str:
    attr = f' TargetMode="{mode}"' if mode else ""
    return f'<Relationship Id="rIdQ1" Type="{IMAGE}" Target="{target}"{attr}/>'


OUTSIDE_TARGETS = [
    "file:///C:/Windows/win.ini",
    "FILE:///etc/passwd",
    "http://127.0.0.1:8765/x.png",
    "https://internal.example/x.png",
    "\\\\server\\share\\x.png",
    "\\127.0.0.1\\share\\y.png",
    "media\\image1.png",
    "//host/x.png",
    "//127.0.0.1/share/x.png",
    "vnd.sun.star.webdav://127.0.0.1/x.png",
    "vnd.sun.star.help://x",
    "vnd.sun.star.script:Standard.Module1.Main",
    "ftp://host/x.png",
    "smb://host/share/x.png",
    "mailto:a@example.com",
    "data:image/png;base64,AAAA",
    "x:y",
    " file:///C:/Windows/win.ini",
    "fi&#9;le:///C:/Windows/win.ini",
    "file%3A///C:/Windows/win.ini",
    "%5C%5Cserver%5Cshare%5Cx.png",
    "%2F%2Fhost/x.png",
]


@pytest.mark.parametrize("target", OUTSIDE_TARGETS)
def test_a_relationship_target_outside_the_package_is_refused_even_if_not_marked_external(target):
    refuses(h.add_relationship(base(), rel(target)))


@pytest.mark.parametrize("mode", ["Internal", "internal", " "])
def test_an_internal_marked_url_target_is_refused_too(mode):
    refuses(h.add_relationship(base(), rel("http://127.0.0.1/x.png", mode)))


def test_ordinary_targets_still_pass():
    for target in ("media/image1.png", "../customXml/item1.xml", "/word/styles.xml", "header1.xml"):
        assert not _outside_target(target), target
    check_docx_safe(base())
    check_docx_safe(h.make_docx(["a"], header="H", footer="F", table=[["b"]]))


def test_a_url_in_a_relationships_part_attribute_is_scanned():
    docx = h.add_relationship(
        base(), f'<Relationship Id="http://127.0.0.1/x" Type="{IMAGE}" Target="media/a.png"/>'
    )
    refuses(docx, "outside itself")


@pytest.mark.parametrize(
    "value",
    ["//127.0.0.1/x.png", "vnd.sun.star.webdav://127.0.0.1/x.png", "//host", "\\\\host\\x"],
)
def test_vml_href_forms_without_a_scheme_are_refused(value):
    shape = (
        f'<w:p><w:r><w:pict><v:shape {VML}><v:imagedata o:href="{value}"/></v:shape></w:pict>'
        "</w:r></w:p>"
    )
    refuses(s.with_body_xml(base(), shape), "outside itself")


def test_a_vml_part_with_such_a_value_is_refused_as_text():
    part = f'<xml {VML}><v:shape><v:imagedata o:href="//127.0.0.1/x.png"/></v:shape></xml>'
    docx = s.add_part(
        base(),
        "word/drawings/vmlDrawing1.vml",
        part.encode(),
        content_type="application/vnd.openxmlformats-officedocument.vmlDrawing",
        rel_type=f"{s.OFFICE_REL}/vmlDrawing",
    )
    refuses(docx, "outside itself")


def test_values_that_only_look_a_little_like_urls_still_pass():
    ok = '<w:p><w:r><w:t w:rsidR="/word/a:b">Hello 12/03/2026 and a//b</w:t></w:r></w:p>'
    check_docx_safe(s.with_body_xml(base(), ok))
