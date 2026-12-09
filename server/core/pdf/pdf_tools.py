"""Merging PDFs, stamping a footer and reading text (CONTRACTS section 4.24, pypdf)."""

from __future__ import annotations

import io
import unicodedata

import structlog
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)

from core.errors import ValidationFailed

log = structlog.get_logger("hrms.pdf")

FOOTER_FONT = "HrmsFooter"
FOOTER_SIZE = 8
FOOTER_MARGIN_X = 36
FOOTER_BASELINE_Y = 18
MAX_PARTS = 50
MAX_PAGES = 500

_REPLACEMENTS = {
    "₹": "Rs ",  # rupee sign
    "–": "-",
    "—": "-",
    "‘": "'",
    "’": "'",
    "“": '"',
    "”": '"',
    "…": "...",
    "•": "*",
    " ": " ",
}


def to_latin1(text: str) -> str:
    """Footer text for the built-in Helvetica font: common symbols mapped, accents kept, anything
    else dropped with a log line (no personal data in the log)."""
    out: list[str] = []
    changed = False
    for char in text:
        if char in _REPLACEMENTS:
            out.append(_REPLACEMENTS[char])
            changed = True
        elif 0x20 <= ord(char) <= 0x7E or 0xA0 <= ord(char) <= 0xFF:
            out.append(char)
        else:
            base = unicodedata.normalize("NFKD", char)
            ascii_part = "".join(c for c in base if 0x20 <= ord(c) <= 0x7E)
            out.append(ascii_part or "?")
            changed = True
    if changed:
        log.info("pdf.footer_transliterated")
    return "".join(out)


def _escape(text: str) -> bytes:
    raw = text.encode("latin-1", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _stamp(page, text: str, writer: PdfWriter) -> None:
    """Append ``text`` at the bottom left of the page, in a content stream of its own."""
    page.transfer_rotation_to_content()
    box = page.mediabox
    x = float(box.left) + FOOTER_MARGIN_X
    y = float(box.bottom) + FOOTER_BASELINE_Y
    stream = DecodedStreamObject()
    stream.set_data(
        b"q BT 0.35 g /"
        + FOOTER_FONT.encode()
        + b" %d Tf %.2f %.2f Td (" % (FOOTER_SIZE, x, y)
        + _escape(text)
        + b") Tj ET Q"
    )
    stream_ref = writer._add_object(stream)

    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )
    resources = page.get("/Resources")
    resources = (
        DictionaryObject(resources.get_object()) if resources is not None else (DictionaryObject())
    )
    fonts_obj = resources.get("/Font")
    fonts = DictionaryObject(fonts_obj.get_object()) if fonts_obj is not None else None
    fonts = fonts if fonts is not None else DictionaryObject()
    fonts[NameObject("/" + FOOTER_FONT)] = font
    resources[NameObject("/Font")] = fonts
    page[NameObject("/Resources")] = resources

    # Wrap the old content in q ... Q so a page that leaves its graphics state unbalanced cannot
    # distort the footer.
    old = page.get("/Contents")
    head = DecodedStreamObject()
    head.set_data(b"q")
    tail = DecodedStreamObject()
    tail.set_data(b"Q")
    contents = ArrayObject([writer._add_object(head)])
    if old is not None:
        old = old.get_object()
        if isinstance(old, ArrayObject):
            contents.extend(old)
        else:
            contents.append(page.raw_get("/Contents"))
    contents.append(writer._add_object(tail))
    contents.append(stream_ref)
    page[NameObject("/Contents")] = contents
    page[NameObject("/Rotate")] = NumberObject(0)


# Per-page keys that can carry actions (JavaScript, Launch, URI, SubmitForm, ImportData) or form
# widgets. A resume is untrusted input that staff open in a viewer, so none of it is carried over.
# Document-level /OpenAction, /Names, /AcroForm and /AA are never copied: the writer starts empty
# and ``add_page`` copies pages only.
_ACTIVE_PAGE_KEYS = ("/Annots", "/AA")


def _strip_active_content(page) -> None:
    for key in _ACTIVE_PAGE_KEYS:
        if key in page:
            del page[key]


def merge_pdfs(parts: list[bytes], *, footer: str | None = None) -> bytes:
    """Join PDFs in order. ``footer`` (if given) is stamped on every page of the result in
    Helvetica 8 pt; ``{page}`` and ``{pages}`` in it become the page number and the page count.
    Text outside Latin-1 is transliterated (see ``to_latin1``)."""
    if not parts:
        raise ValidationFailed("There is nothing to merge.", code="VALIDATION_ERROR")
    if len(parts) > MAX_PARTS:
        raise ValidationFailed("Too many documents to merge.", code="VALIDATION_ERROR")
    writer = PdfWriter()
    for index, part in enumerate(parts, start=1):
        try:
            reader = PdfReader(io.BytesIO(part))
            if reader.is_encrypted:
                raise ValueError("encrypted")
            if len(reader.pages) == 0 or len(writer.pages) + len(reader.pages) > MAX_PAGES:
                raise ValueError("pages")
            for page in reader.pages:
                _strip_active_content(page)  # before add_page: cloning would copy the actions
                writer.add_page(page)
        except Exception:  # noqa: BLE001 - pypdf raises many types for damaged files
            raise ValidationFailed(
                f"Document {index} is not a readable PDF.", code="VALIDATION_ERROR"
            ) from None
    if footer:
        template = to_latin1(footer)
        total = len(writer.pages)
        for number, page in enumerate(writer.pages, start=1):
            text = template.replace("{page}", str(number)).replace("{pages}", str(total))
            _stamp(page, text, writer)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def pdf_text(pdf: bytes) -> list[str]:
    """The text of each page, in order."""
    try:
        reader = PdfReader(io.BytesIO(pdf))
        return [(page.extract_text() or "") for page in reader.pages]
    except Exception:  # noqa: BLE001
        raise ValidationFailed("That is not a readable PDF.", code="VALIDATION_ERROR") from None
