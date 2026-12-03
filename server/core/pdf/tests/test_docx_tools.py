import io
import zipfile

import pytest

from core.errors import ValidationFailed
from core.pdf import check_docx_safe, docx_fields, docx_text, render_docx
from core.pdf import docx_tools as tools
from core.pdf.tests import helpers as h

pytestmark = pytest.mark.django_db  # the session fixtures need the test database

ALLOWED = {"candidate_name", "designation", "company_name"}


def _zip_text(docx: bytes, name: str = "word/document.xml") -> str:
    return zipfile.ZipFile(io.BytesIO(docx)).read(name).decode("utf-8")


# --- text and fields ----------------------------------------------------------------------------


def test_docx_text_reads_body_tables_headers_and_footers():
    docx = h.make_docx(
        ["First line", "Second line"],
        header="Letterhead",
        footer="Confidential footer",
        table=[["Cell A", "Cell B"]],
    )
    lines = docx_text(docx)
    assert lines[:2] == ["First line", "Second line"]
    for expected in ("Cell A", "Cell B", "Letterhead", "Confidential footer"):
        assert expected in lines


def test_docx_text_includes_deleted_tracked_text_and_skips_blank_paragraphs():
    docx = h.make_docx(["Visible"])
    deleted = (
        b'<w:p><w:del w:id="1" w:author="a"><w:r><w:delText>hidden salary</w:delText></w:r>'
        b"</w:del></w:p><w:p/>"
    )
    tampered = h.rewrite(
        docx, edit={h.DOCUMENT: lambda d: d.replace(b"</w:body>", deleted + b"</w:body>")}
    )
    assert docx_text(tampered, include_properties=False) == ["Visible", "hidden salary"]


def test_docx_fields_finds_every_part_and_reports_odd_expressions():
    docx = h.make_docx(
        ["Dear {{ candidate_name }}", "Role: {{designation}}"],
        header="{{ company_name }}",
        footer="Ref {{ reference_no }}",
        table=[["{{ location }}"]],
        title="Offer for {{ candidate_name }}",
    )
    assert docx_fields(docx) == {
        "candidate_name",
        "designation",
        "company_name",
        "reference_no",
        "location",
    }
    odd = docx_fields(h.make_docx(["{{ ''.__class__ }}", "{% if x %}y{% endif %}", "{{ a.b }}"]))
    assert "{{ ''.__class__ }}" in odd
    assert "{{ a.b }}" in odd
    assert "{% if x %}" in odd


def test_docx_fields_empty_for_plain_letter():
    assert docx_fields(h.make_docx(["No fields here."])) == set()


# --- render --------------------------------------------------------------------------------------


def test_render_fills_allowed_fields_everywhere():
    docx = h.make_docx(
        ["Dear {{ candidate_name }}, role {{ designation }}"],
        header="{{ company_name }} Ltd",
        title="Offer {{ candidate_name }}",
    )
    out = render_docx(
        docx,
        {"candidate_name": "Asha Rao", "designation": "Audit Associate", "company_name": "VDTC"},
        allowed_fields=ALLOWED,
    )
    lines = docx_text(out)
    assert "Dear Asha Rao, role Audit Associate" in lines
    assert "VDTC Ltd" in lines
    assert "{{" not in " ".join(lines)
    check_docx_safe(out)


def test_render_escapes_markup_in_values():
    docx = h.make_docx(["Name: {{ candidate_name }}"])
    out = render_docx(docx, {"candidate_name": "A & B <b>x</b>"}, allowed_fields={"candidate_name"})
    assert "A &amp; B &lt;b&gt;x&lt;/b&gt;" in _zip_text(out)
    assert docx_text(out, include_properties=False) == ["Name: A & B <b>x</b>"]


def test_render_strips_control_characters_and_line_breaks():
    out = render_docx(
        h.make_docx(["{{ candidate_name }}"]),
        {"candidate_name": "A\x00B\x0bC\nD"},
        allowed_fields={"candidate_name"},
    )
    assert docx_text(out, include_properties=False) == ["ABC D"]


def test_render_unknown_field_is_refused_and_named():
    docx = h.make_docx(["{{ candidate_name }} earns {{ salary }}"])
    with pytest.raises(ValidationFailed) as err:
        render_docx(docx, {"candidate_name": "A"}, allowed_fields=ALLOWED)
    assert err.value.code == "UNKNOWN_MERGE_FIELD"
    assert "salary" in err.value.detail
    assert err.value.field_errors == {"mergeFields": ["salary"]}


@pytest.mark.parametrize(
    "payload",
    [
        "{{ ''.__class__ }}",
        "{{ ''.__class__.__mro__[1].__subclasses__() }}",
        "{{ candidate_name.__class__ }}",
        "{{ candidate_name.upper() }}",
        "{{ candidate_name|upper }}",
        "{{ config }}",
        "{{ lipsum.__globals__ }}",
        "{{ cycler.__init__.__globals__ }}",
        "{{ 7*7 }}",
        "{% for i in range(10) %}x{% endfor %}",
        "{% include 'x' %}",
        "{% set a = 1 %}",
    ],
)
def test_sandbox_blocks_anything_but_bare_names(payload):
    docx = h.make_docx([payload])
    with pytest.raises(ValidationFailed) as err:
        render_docx(docx, {"candidate_name": "A"}, allowed_fields=ALLOWED)
    assert err.value.code == "UNKNOWN_MERGE_FIELD"


def test_sandbox_blocks_dunder_even_if_the_pre_check_were_bypassed():
    """Defence in depth: the environment itself refuses attribute access and calls."""
    env = tools._environment()
    with pytest.raises(Exception) as err:
        env.from_string("{{ ''.__class__ }}").render()
    assert "unsafe" in str(err.value).lower() or "SecurityError" in type(err.value).__name__
    with pytest.raises(Exception):  # noqa: B017 - SecurityError, not exported by name
        env.from_string("{{ x.upper() }}").render(x="a")


def test_sandbox_blocks_payload_in_core_properties_and_header():
    for docx in (
        h.make_docx(["ok"], title="{{ ''.__class__ }}"),
        h.make_docx(["ok"], header="{{ cycler.__init__ }}"),
        h.make_docx(["ok"], footer="{{ x.y }}"),
    ):
        with pytest.raises(ValidationFailed) as err:
            render_docx(docx, {}, allowed_fields=ALLOWED)
        assert err.value.code == "UNKNOWN_MERGE_FIELD"


def test_render_requires_a_value_for_each_used_field():
    docx = h.make_docx(["{{ candidate_name }} {{ designation }}"])
    with pytest.raises(ValidationFailed) as err:
        render_docx(docx, {"candidate_name": "A"}, allowed_fields=ALLOWED)
    assert err.value.code == "VALIDATION_ERROR" and "designation" in err.value.detail


def test_render_values_must_be_plain_strings_and_short():
    docx = h.make_docx(["{{ candidate_name }}"])
    for bad in (5, None, ["a"], {"a": 1}, object()):
        with pytest.raises(ValidationFailed):
            render_docx(docx, {"candidate_name": bad}, allowed_fields=ALLOWED)
    with pytest.raises(ValidationFailed):
        render_docx(docx, {"candidate_name": "x" * 501}, allowed_fields=ALLOWED)


def test_render_ignores_context_keys_outside_the_allowed_fields():
    out = render_docx(
        h.make_docx(["{{ candidate_name }}"]),
        {"candidate_name": "A", "salary": "99"},
        allowed_fields={"candidate_name"},
    )
    assert docx_text(out, include_properties=False) == ["A"]
    assert "99" not in _zip_text(out)


def test_render_refuses_an_unsafe_template_first():
    with pytest.raises(ValidationFailed) as err:
        render_docx(
            h.with_macro(h.make_docx(["{{ candidate_name }}"])),
            {"candidate_name": "A"},
            allowed_fields=ALLOWED,
        )
    assert err.value.code == "DOCX_UNSAFE"


def test_unbalanced_braces_are_a_clean_error():
    with pytest.raises(ValidationFailed) as err:
        render_docx(h.make_docx(["Dear {{ candidate_name"]), {}, allowed_fields=ALLOWED)
    assert err.value.code in {"UNKNOWN_MERGE_FIELD", "VALIDATION_ERROR"}


# --- check_docx_safe -----------------------------------------------------------------------------


def test_clean_document_passes():
    check_docx_safe(h.make_docx(["Hello"], header="h", footer="f", table=[["a"]]))


@pytest.mark.parametrize(
    "factory",
    [
        h.with_macro,
        h.with_macro_content_type_only,
        h.with_external_hyperlink,
        h.with_external_image,
        h.with_ole_object,
        h.with_ole_element,
        lambda d: h.with_field(d, 'INCLUDETEXT "file:///C:/Windows/win.ini"'),
        lambda d: h.with_field(d, 'INCLUDEPICTURE "http://169.254.169.254/x.png"'),
        lambda d: h.with_field(d, "INCLUDETEXT \\\\\\\\server\\\\share\\\\a.docx", split=True),
        lambda d: h.with_field(d, 'LINK Excel.Sheet.12 "C:\\\\a.xlsx" "Sheet1!R1C1"'),
        lambda d: h.with_field(d, 'DDEAUTO c:\\\\windows\\\\system32\\\\cmd.exe "/k calc.exe"'),
        lambda d: h.with_field(d, 'MACROBUTTON AutoOpen "x"'),
        h.with_doctype,
    ],
    ids=[
        "macro",
        "docm-content-type",
        "external-hyperlink",
        "external-image",
        "ole-relationship",
        "ole-element",
        "includetext-file",
        "includepicture-url",
        "includetext-split-runs",
        "link-field",
        "ddeauto",
        "macrobutton",
        "doctype-entities",
    ],
)
def test_hostile_documents_are_refused(factory):
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(factory(h.make_docx(["Dear {{ candidate_name }}"])))
    assert err.value.code == "DOCX_UNSAFE"


def test_oversized_document_is_refused():
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(h.oversized_docx())
    assert err.value.code == "DOCX_UNSAFE" and "larger" in err.value.detail


def test_zip_bomb_over_the_total_cap_is_refused():
    bomb = h.zip_bomb_docx()
    assert len(bomb) < 1024 * 1024  # a small file that would expand to 80 MB
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(bomb)
    assert err.value.code == "DOCX_UNSAFE"


def test_high_expansion_ratio_is_refused_even_under_the_total_cap():
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(h.ratio_bomb_docx())
    assert err.value.code == "DOCX_UNSAFE" and "bomb" in err.value.detail


def test_member_that_lies_about_its_size_is_cut_off_while_reading(monkeypatch):
    docx = h.make_docx(["Hello"])
    monkeypatch.setattr(tools, "MAX_PART_BYTES", 100)  # the document part is bigger than this
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(docx)
    assert err.value.code == "DOCX_UNSAFE"


def test_zip_with_too_many_entries_is_refused():
    docx = h.rewrite(h.make_docx(), add={f"word/media/x{i}.txt": b"a" for i in range(2100)})
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(docx)
    assert err.value.code == "DOCX_UNSAFE"


@pytest.mark.parametrize("data", [b"", b"not a zip at all", b"PK\x03\x04garbage"])
def test_not_a_docx_is_refused(data):
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(data)
    assert err.value.code == "DOCX_UNSAFE"


def test_a_plain_zip_without_word_parts_is_refused():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(ValidationFailed):
        check_docx_safe(out.getvalue())


def test_zip_slip_member_names_are_refused():
    docx = h.rewrite(h.make_docx(), add={"../evil.txt": b"x"})
    with pytest.raises(ValidationFailed) as err:
        check_docx_safe(docx)
    assert err.value.code == "DOCX_UNSAFE"
