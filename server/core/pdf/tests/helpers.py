"""Builders for test documents: a clean .docx made with python-docx and hostile variants made by
rewriting its zip. Nothing here is imported by production code."""

from __future__ import annotations

import io
import os
import zipfile

from docx import Document

CONTENT_TYPES = "[Content_Types].xml"
DOC_RELS = "word/_rels/document.xml.rels"
DOCUMENT = "word/document.xml"


def make_docx(
    paragraphs: list[str] | None = None,
    *,
    header: str | None = None,
    footer: str | None = None,
    table: list[list[str]] | None = None,
    title: str | None = None,
) -> bytes:
    doc = Document()
    for text in paragraphs or ["Dear {{ candidate_name }},"]:
        doc.add_paragraph(text)
    if table:
        grid = doc.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, text in enumerate(row):
                grid.cell(r, c).text = text
    if header is not None:
        doc.sections[0].header.paragraphs[0].text = header
    if footer is not None:
        doc.sections[0].footer.paragraphs[0].text = footer
    if title is not None:
        doc.core_properties.title = title
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def rewrite(
    docx: bytes,
    *,
    replace: dict[str, bytes] | None = None,
    add: dict[str, bytes] | None = None,
    edit: dict[str, callable] | None = None,
    compress: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    """A copy of ``docx`` with members replaced, added or edited (``edit`` maps a name to a
    function bytes -> bytes)."""
    src = zipfile.ZipFile(io.BytesIO(docx))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compress) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if replace and info.filename in replace:
                data = replace[info.filename]
            if edit and info.filename in edit:
                data = edit[info.filename](data)
            dst.writestr(info.filename, data)
        for name, data in (add or {}).items():
            dst.writestr(name, data)
    return out.getvalue()


def add_relationship(docx: bytes, rel_xml: str) -> bytes:
    def edit(data: bytes) -> bytes:
        return data.replace(b"</Relationships>", rel_xml.encode() + b"</Relationships>")

    return rewrite(docx, edit={DOC_RELS: edit})


def with_external_hyperlink(docx: bytes, url: str = "http://169.254.169.254/latest") -> bytes:
    return add_relationship(
        docx,
        f'<Relationship Id="rIdX1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        f'relationships/hyperlink" Target="{url}" TargetMode="External"/>',
    )


def with_external_image(docx: bytes, url: str = "http://internal.example/logo.png") -> bytes:
    return add_relationship(
        docx,
        f'<Relationship Id="rIdX2" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        f'relationships/image" Target="{url}" TargetMode="External"/>',
    )


def with_macro(docx: bytes) -> bytes:
    def edit(data: bytes) -> bytes:
        return data.replace(
            b"</Types>",
            b'<Override PartName="/word/vbaProject.bin" '
            b'ContentType="application/vnd.ms-office.vbaProject"/></Types>',
        )

    return rewrite(
        docx,
        add={"word/vbaProject.bin": b"\xd0\xcf\x11\xe0 fake macro"},
        edit={CONTENT_TYPES: edit},
    )


def with_macro_content_type_only(docx: bytes) -> bytes:
    """A .docm: the main part's content type says macro-enabled, no vbaProject member."""

    def edit(data: bytes) -> bytes:
        return data.replace(
            b"wordprocessingml.document.main+xml",
            b"wordprocessingml.document.macroEnabled.main+xml",
        )

    return rewrite(docx, edit={CONTENT_TYPES: edit})


def with_ole_object(docx: bytes) -> bytes:
    return rewrite(
        docx,
        add={"word/embeddings/oleObject1.bin": b"OLE"},
        edit={
            DOC_RELS: lambda d: d.replace(
                b"</Relationships>",
                b'<Relationship Id="rIdO1" Type="http://schemas.openxmlformats.org/officeDocument/'
                b'2006/relationships/oleObject" Target="embeddings/oleObject1.bin"/>'
                b"</Relationships>",
            )
        },
    )


def with_ole_element(docx: bytes) -> bytes:
    """An ``o:OLEObject`` element in the body, with no member or relationship to give it away."""

    def edit(data: bytes) -> bytes:
        return data.replace(
            b"</w:body>",
            b'<w:p><w:r><w:object><o:OLEObject xmlns:o="urn:schemas-microsoft-com:office:office" '
            b'Type="Link" ProgID="Word.Document" r:id="rIdZ"/></w:object></w:r></w:p></w:body>',
        )

    return rewrite(docx, edit={DOCUMENT: edit})


def with_field(docx: bytes, instruction: str, *, split: bool = False) -> bytes:
    """A complex field with the given instruction (optionally split across two runs)."""
    parts = [instruction[: len(instruction) // 2], instruction[len(instruction) // 2 :]]
    if not split:
        parts = [instruction]
    runs = "".join(f'<w:r><w:instrText xml:space="preserve">{p}</w:instrText></w:r>' for p in parts)
    field = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        + runs
        + '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:t>x</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    return rewrite(
        docx, edit={DOCUMENT: lambda d: d.replace(b"</w:body>", field.encode() + b"</w:body>")}
    )


def with_doctype(docx: bytes) -> bytes:
    def edit(data: bytes) -> bytes:
        marker = b"<w:document"
        bomb = b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>'
        return data.replace(marker, bomb + marker, 1)

    return rewrite(docx, edit={DOCUMENT: edit})


def oversized_docx(extra_bytes: int = 11 * 1024 * 1024) -> bytes:
    """A real .docx plus an incompressible member, over the 10 MB cap."""
    return rewrite(
        make_docx(),
        add={"word/media/blob.bin": os.urandom(extra_bytes)},
        compress=zipfile.ZIP_STORED,
    )


def zip_bomb_docx(uncompressed: int = 80 * 1024 * 1024) -> bytes:
    """A few KB of zip that expands to ``uncompressed`` bytes."""
    return rewrite(make_docx(), add={"word/media/bomb.bin": b"\0" * uncompressed})


def ratio_bomb_docx(uncompressed: int = 20 * 1024 * 1024) -> bytes:
    """Under the total cap but with an expansion ratio far above any real document."""
    return rewrite(make_docx(), add={"word/media/bomb.bin": b"\0" * uncompressed})
