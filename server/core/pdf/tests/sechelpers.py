"""More builders for the security regression tests (parts added to a package, split fields)."""

from __future__ import annotations

import io
import zipfile

from core.pdf.tests.helpers import CONTENT_TYPES, DOC_RELS, DOCUMENT, rewrite

NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WML_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml"


def add_part(
    docx: bytes,
    name: str,
    xml: bytes,
    *,
    content_type: str,
    rel_type: str | None = None,
    rel_id: str = "rIdX9",
    referenced: bool = True,
) -> bytes:
    """Add a part with its content type override and (optionally) a relationship from the main
    document, so it counts as part of the package."""

    def types(data: bytes) -> bytes:
        override = f'<Override PartName="/{name}" ContentType="{content_type}"/>'.encode()
        return data.replace(b"</Types>", override + b"</Types>")

    edits: dict = {CONTENT_TYPES: types}
    if referenced:
        kind = rel_type or f"{OFFICE_REL}/{name.split('/')[-1].split('.')[0]}"
        target = name.removeprefix("word/")
        rel = f'<Relationship Id="{rel_id}" Type="{kind}" Target="{target}"/>'.encode()
        edits[DOC_RELS] = lambda data: data.replace(b"</Relationships>", rel + b"</Relationships>")
    return rewrite(docx, add={name: xml}, edit=edits)


def w_part(root: str, body: str) -> bytes:
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{root} xmlns:w="{NS_W}" '
        f'xmlns:r="{OFFICE_REL}">{body}</w:{root}>'
    ).encode()


def field_paragraph(*instr_runs: str) -> str:
    """A complex field whose instruction is split over the given runs."""
    runs = "".join(
        f'<w:r><w:instrText xml:space="preserve">{part}</w:instrText></w:r>' for part in instr_runs
    )
    return (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        + runs
        + '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>x</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )


def with_body_xml(docx: bytes, fragment: str) -> bytes:
    return rewrite(
        docx, edit={DOCUMENT: lambda d: d.replace(b"</w:body>", fragment.encode() + b"</w:body>")}
    )


def rename(docx: bytes, old: str, new: str) -> bytes:
    """Rename a member and every reference to it (relationship targets, content types)."""
    zin = zipfile.ZipFile(io.BytesIO(docx))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename.endswith((".rels", "[Content_Types].xml")):
                data = data.replace(old.encode(), new.encode()).replace(
                    old.split("/")[-1].encode(), new.split("/")[-1].encode()
                )
            zo.writestr(new if info.filename == old else info.filename, data)
    return out.getvalue()


def member_names(docx: bytes) -> list[str]:
    return zipfile.ZipFile(io.BytesIO(docx)).namelist()
