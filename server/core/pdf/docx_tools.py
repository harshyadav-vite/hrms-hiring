"""Reading, vetting and filling .docx files (CONTRACTS section 4.24).

Threat model: the template is uploaded by staff, but a stolen account or a careless download must
not turn the PDF pipeline into a way to read files, call internal URLs or run macros. So:

* ``check_docx_safe`` refuses anything that could make LibreOffice (or Word) fetch or run something:
  external relationships (hyperlinks too: the brief says all of them), macros, OLE and ActiveX
  objects, linked or included content fields, DOCTYPE / entity declarations, encrypted or oversized
  archives, zip bombs.
* ``render_docx`` fills ``{{ field }}`` placeholders in a Jinja *sandbox*: only bare names are
  accepted (no attribute access, calls, filters, logic or literals), values are plain strings and
  output is XML-escaped.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile

import structlog
from docxtpl import DocxTemplate
from jinja2 import StrictUndefined, TemplateError, nodes
from jinja2.sandbox import SandboxedEnvironment
from lxml import etree

from core.errors import ValidationFailed

log = structlog.get_logger("hrms.pdf")

MAX_DOCX_BYTES = 10 * 1024 * 1024  # compressed (templates and letters are a few hundred KB)
MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # all entries together (same as core.storage)
MAX_ENTRIES = 2000
MAX_PART_BYTES = 20 * 1024 * 1024  # one XML part
MAX_RATIO = 200  # per entry: uncompressed / compressed; above this and over 1 MB is a zip bomb
MAX_VALUE_CHARS = 500

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_P, _T, _DEL_T = f"{{{W}}}p", f"{{{W}}}t", f"{{{W}}}delText"
_TAB, _BR, _CR, _NBH = f"{{{W}}}tab", f"{{{W}}}br", f"{{{W}}}cr", f"{{{W}}}noBreakHyphen"
_INSTR, _FLDSIMPLE = f"{{{W}}}instrText", f"{{{W}}}fldSimple"

# Relationship types that must never appear, whatever their target.
_BAD_REL_TYPES = (
    "/oleobject",
    "/package",
    "/control",
    "/vbaproject",
    "/vbadata",
    "/attachedtemplate",
    "/subdocument",
    "/afchunk",
    "/frame",
    "/externallink",
    "/activex",
)
# Package member names that betray macros, embedded objects or ActiveX.
_BAD_NAME = re.compile(
    r"(^|/)(vbaProject\.bin|vbaData\.xml|vbaProjectSignature\.bin)$"
    r"|(^|/)(embeddings|activeX|externalLinks)/"
    r"|oleObject[^/]*$",
    re.IGNORECASE,
)
# Field codes that fetch, link or run something.
_BAD_FIELD = re.compile(
    r"\b(INCLUDETEXT|INCLUDEPICTURE|LINK|DDE|DDEAUTO|IMPORT|DATABASE|MACROBUTTON|AUTOTEXT"
    r"|AUTOTEXTLIST|GOTOBUTTON|HYPERLINK)\b",
    re.IGNORECASE,
)
# Elements that embed objects or foreign content.
_BAD_ELEMENTS = frozenset({"OLEObject", "control", "altChunk", "subDoc", "movie"})
_DTD = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_REQUIRED = ("[Content_Types].xml", "word/document.xml")


def _unsafe(detail: str) -> ValidationFailed:
    return ValidationFailed(detail, code="DOCX_UNSAFE")


def _parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
    )


class _Package:
    """A bounded, read-only view of a .docx zip: every read is size-capped (header sizes lie)."""

    def __init__(self, data: bytes) -> None:
        if not data:
            raise _unsafe("The file is empty.")
        if len(data) > MAX_DOCX_BYTES:
            raise _unsafe(
                f"The document is larger than the {MAX_DOCX_BYTES // (1024 * 1024)} MB limit."
            )
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise _unsafe("This is not a valid Word (.docx) file.") from None
        infos = self.zip.infolist()
        if len(infos) > MAX_ENTRIES:
            raise _unsafe("The document has too many parts to be a normal letter.")
        total = 0
        names: set[str] = set()
        for info in infos:
            name = info.filename
            if name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/"):
                raise _unsafe("The document contains a part with an unsafe name.")
            if name in names:
                raise _unsafe("The document contains duplicate parts.")
            names.add(name)
            if info.flag_bits & 0x1:
                raise _unsafe("Password-protected documents are not accepted.")
            total += info.file_size
            if total > MAX_UNCOMPRESSED_BYTES:
                raise _unsafe("The document expands to far more than a normal letter.")
            if info.file_size > 1024 * 1024 and info.compress_size * MAX_RATIO < info.file_size:
                raise _unsafe("The document looks like a decompression bomb.")
        self.names = names
        self.budget = MAX_UNCOMPRESSED_BYTES
        if any(needed not in names for needed in _REQUIRED):
            raise _unsafe("This is not a valid Word (.docx) file.")

    def read(self, name: str, limit: int | None = None) -> bytes:
        """Read one member: never more than ``limit`` bytes, nor more than what is left of the
        package budget, whatever the zip headers claim."""
        cap = min(MAX_PART_BYTES if limit is None else limit, self.budget)
        try:
            with self.zip.open(name) as handle:
                data = handle.read(cap + 1)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError):
            raise _unsafe("The document is damaged.") from None
        if len(data) > cap:
            raise _unsafe("The document expands to far more than a normal letter.")
        self.budget -= len(data)
        return data

    def xml_names(self) -> list[str]:
        return sorted(n for n in self.names if n.endswith((".xml", ".rels", ".vml")))

    def close(self) -> None:
        self.zip.close()


def _check_rels(data: bytes) -> None:
    try:
        root = etree.fromstring(data, _parser())
    except etree.XMLSyntaxError:
        raise _unsafe("The document contains a damaged relationships part.") from None
    for rel in root.iter(f"{{{REL}}}Relationship"):
        mode = (rel.get("TargetMode") or "").strip().lower()
        rtype = (rel.get("Type") or "").lower()
        if mode == "external":
            raise _unsafe(
                "The document links to something outside itself (a web address, file or "
                "template). Remove the link and upload it again."
            )
        if any(rtype.endswith(bad) for bad in _BAD_REL_TYPES):
            raise _unsafe(
                "The document contains an embedded object, macro or linked content, "
                "which is not allowed."
            )


def _check_part_xml(data: bytes, name: str) -> None:
    if _DTD.search(data):
        raise _unsafe("The document contains entity declarations, which are not allowed.")
    try:
        root = etree.fromstring(data, _parser())
    except etree.XMLSyntaxError:
        if name.endswith(".vml"):  # legacy drawings are not always well formed
            return
        raise _unsafe("The document contains a damaged part.") from None
    for element in root.iter():
        tag = element.tag
        if isinstance(tag, str) and etree.QName(tag).localname in _BAD_ELEMENTS:
            raise _unsafe(
                "The document contains an embedded object or linked content, which is not allowed."
            )
    # Field codes can be split across runs, so test the joined text.
    instructions = [(e.text or "") for e in root.iter(_INSTR)]
    instructions += [e.get(f"{{{W}}}instr", "") for e in root.iter(_FLDSIMPLE)]
    if instructions and _BAD_FIELD.search(" ".join(instructions)):
        raise _unsafe(
            "The document contains a field that fetches or runs other content "
            "(for example INCLUDETEXT, INCLUDEPICTURE or LINK). Remove it and upload again."
        )


def check_docx_safe(docx: bytes) -> None:
    """Refuse a document that could make the converter fetch or run something (SSRF, macros).

    Raises ``ValidationFailed(code="DOCX_UNSAFE")`` for: a damaged or oversized archive (caps on
    size, entry count and expansion ratio), external relationships, macros (``vbaProject``), OLE
    and ActiveX objects, ``INCLUDETEXT`` / ``INCLUDEPICTURE`` / ``LINK`` style fields,
    ``altChunk``, and DOCTYPE or ENTITY declarations in any XML part.
    """
    package = _Package(docx)
    try:
        for name in package.names:
            if _BAD_NAME.search(name):
                raise _unsafe(
                    "The document contains a macro or an embedded object, which is not allowed."
                )
        content_types = package.read("[Content_Types].xml")
        if re.search(rb"macroEnabled|vbaProject|oleObject|activeX", content_types, re.IGNORECASE):
            raise _unsafe("The document is macro-enabled or has embedded objects.")
        for name in package.xml_names():
            data = package.read(name)
            if name.endswith(".rels"):
                _check_rels(data)
            else:
                _check_part_xml(data, name)
    finally:
        package.close()


# --- text ---------------------------------------------------------------------------------------


def _paragraph_text(paragraph) -> str:
    out: list[str] = []

    def walk(element) -> None:
        for child in element:
            tag = child.tag
            if tag == _P:  # a paragraph inside a text box: it is visited as its own paragraph
                continue
            if tag in (_T, _DEL_T):
                out.append(child.text or "")
            elif tag == _TAB:
                out.append(" ")
            elif tag in (_BR, _CR):
                out.append(" ")
            elif tag == _NBH:
                out.append("-")
            elif isinstance(tag, str):
                walk(child)

    walk(paragraph)
    return "".join(out)


_TEXT_PARTS = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")


def docx_text(docx: bytes) -> list[str]:
    """The text of the document, one string per non-blank paragraph: body, tables, text boxes,
    headers, footers, footnotes and endnotes. Deleted (tracked) text is included on purpose, so a
    hidden deletion cannot smuggle words past a check."""
    package = _Package(docx)
    lines: list[str] = []
    try:
        names = sorted(
            (n for n in package.names if _TEXT_PARTS.match(n)),
            key=lambda n: (n != "word/document.xml", n),
        )
        for name in names:
            data = package.read(name)
            if _DTD.search(data):
                raise _unsafe("The document contains entity declarations, which are not allowed.")
            try:
                root = etree.fromstring(data, _parser())
            except etree.XMLSyntaxError:
                raise _unsafe("The document contains a damaged part.") from None
            for paragraph in root.iter(_P):
                text = re.sub(r"[  ]+", " ", _paragraph_text(paragraph)).strip()
                if text:
                    lines.append(text)
    finally:
        package.close()
    return lines


# --- template fields ----------------------------------------------------------------------------


class _SandboxEnvironment(SandboxedEnvironment):
    """No attribute access and no calls at all: a merge field is a name looked up in a dict of
    plain strings. Everything else is refused before rendering and, if it ever got through, here."""

    def is_safe_attribute(self, obj, attr, value) -> bool:
        return False

    def is_safe_callable(self, obj) -> bool:
        return False


def _environment() -> _SandboxEnvironment:
    return _SandboxEnvironment(autoescape=True, undefined=StrictUndefined)


_EXPR = re.compile(r"\{\{(.*?)\}\}|\{%(.*?)%\}", re.DOTALL)
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CORE_PROPERTIES = ("author", "comments", "identifier", "language", "subject", "title")


def _template_sources(template: bytes) -> list[tuple[str, bool]]:
    """The Jinja source of every part docxtpl renders: ``(source, is_xml)``. Core properties are
    plain text. The template must already have passed ``check_docx_safe``."""
    try:
        tpl = DocxTemplate(io.BytesIO(template))
        doc = tpl.get_docx()
        sources: list[tuple[str, bool]] = [(tpl.patch_xml(tpl.get_xml()), True)]
        for uri in (tpl.HEADER_URI, tpl.FOOTER_URI):
            for _key, part in tpl.get_headers_footers(uri):
                sources.append((tpl.patch_xml(tpl.get_part_xml(part)), True))
        for part in doc.part.package.parts:
            if part.content_type.endswith("wordprocessingml.footnotes+xml"):
                blob = part.blob.decode("utf-8") if isinstance(part.blob, bytes) else part.blob
                sources.append((tpl.patch_xml(blob), True))
        for prop in _CORE_PROPERTIES:
            value = getattr(doc.core_properties, prop, None)
            if value:
                sources.append((str(value), False))
    except Exception:  # noqa: BLE001 - python-docx raises many types for a damaged package
        raise _unsafe("This is not a valid Word (.docx) file.") from None
    return sources


def _tidy_expression(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().strip("-+").strip())


def _fields_in(sources: list[tuple[str, bool]]) -> set[str]:
    """Bare names as they are; anything else between ``{{ }}`` or ``{% %}`` as its raw text."""
    found: set[str] = set()
    for source, is_xml in sources:
        text = re.sub(r"<[^>]+>", "", source) if is_xml else source
        for match in _EXPR.finditer(text):
            if match.group(1) is not None:
                expr = _tidy_expression(match.group(1))
                found.add(expr if _IDENT.match(expr) else "{{ " + expr + " }}")
            else:
                found.add("{% " + _tidy_expression(match.group(2)) + " %}")
    return found


def docx_fields(template: bytes) -> set[str]:
    """The merge fields used in a template (body, headers, footers, footnotes, properties).

    A bare ``{{ name }}`` gives ``name``. Anything else inside ``{{ }}`` or ``{% %}`` (attribute
    access, calls, filters, logic, literals) is returned as its raw text, for example
    ``{{ ''.__class__ }}``, so the caller's "subset of the allowed fields" check refuses it and
    names it. Raises ``DOCX_UNSAFE`` for an unsafe or damaged document.
    """
    check_docx_safe(template)
    return _fields_in(_template_sources(template))


def _ast_guard(sources: list[tuple[str, bool]], env: _SandboxEnvironment) -> None:
    """Second line of defence: parse each part with Jinja and accept only text and bare names."""
    for source, _is_xml in sources:
        try:
            tree = env.parse(source)
        except TemplateError as exc:
            raise ValidationFailed(
                f"A merge field in the template is not written correctly: {exc}",
                code="UNKNOWN_MERGE_FIELD",
            ) from None
        stack: list[nodes.Node] = list(tree.body)
        while stack:
            node = stack.pop()
            if isinstance(node, nodes.Output):
                stack.extend(node.nodes)
            elif isinstance(node, nodes.TemplateData):
                continue
            elif isinstance(node, nodes.Name) and node.ctx == "load":
                continue
            else:
                raise ValidationFailed(
                    "Only simple merge fields such as {{ candidate_name }} are allowed in a "
                    f"template (found a {type(node).__name__} expression).",
                    code="UNKNOWN_MERGE_FIELD",
                )


_BAD_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _clean_value(name: str, value: object) -> str:
    if not isinstance(value, str):
        raise ValidationFailed(f"The value for {name} must be plain text.", code="VALIDATION_ERROR")
    text = _BAD_XML_CHARS.sub("", unicodedata.normalize("NFC", value))
    text = re.sub(r"[\r\n\t]+", " ", text).strip()
    if len(text) > MAX_VALUE_CHARS:
        raise ValidationFailed(
            f"The value for {name} is longer than {MAX_VALUE_CHARS} characters.",
            code="VALIDATION_ERROR",
        )
    return text


def render_docx(template: bytes, context: dict[str, str], *, allowed_fields: set[str]) -> bytes:
    """Fill a template and return the new .docx bytes.

    * the template passes ``check_docx_safe`` first;
    * every placeholder must be in ``allowed_fields``, else ``UNKNOWN_MERGE_FIELD`` naming it;
    * every placeholder used needs a value (``VALIDATION_ERROR`` otherwise); extra keys in
      ``context`` are ignored;
    * values must be strings (control characters and line breaks are removed); output is escaped.
    """
    check_docx_safe(template)
    sources = _template_sources(template)
    used = _fields_in(sources)
    unknown = sorted(f for f in used if f not in allowed_fields)
    if unknown:
        raise ValidationFailed(
            "The template uses merge fields that are not allowed: " + ", ".join(unknown) + ".",
            code="UNKNOWN_MERGE_FIELD",
            field_errors={"mergeFields": unknown},
        )
    env = _environment()
    _ast_guard(sources, env)
    values = {k: _clean_value(k, v) for k, v in context.items() if k in allowed_fields}
    missing = sorted(f for f in used if f not in values)
    if missing:
        raise ValidationFailed(
            "No value was given for: " + ", ".join(missing) + ".", code="VALIDATION_ERROR"
        )
    try:
        tpl = DocxTemplate(io.BytesIO(template))
        tpl.render(values, jinja_env=env, autoescape=True)
        out = io.BytesIO()
        tpl.save(out)
    except TemplateError as exc:
        log.warning("pdf.render_failed", error=type(exc).__name__)
        raise ValidationFailed(
            "The template could not be filled in. Check that every merge field is written "
            "like {{ candidate_name }}.",
            code="UNKNOWN_MERGE_FIELD",
        ) from None
    return out.getvalue()
