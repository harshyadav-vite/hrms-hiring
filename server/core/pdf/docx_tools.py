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
import posixpath
import re
import unicodedata
import zipfile
from urllib.parse import unquote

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

MAX_PARTS_PER_RELS = 5000

REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
MAIN_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
OFFICE_DOC_REL = "/officedocument"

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
_BAD_NAME = re.compile(
    r"(^|/)(vbaProject\.bin|vbaData\.xml|vbaProjectSignature\.bin)$"
    r"|(^|/)(embeddings|activeX|externalLinks)/"
    r"|oleObject[^/]*$",
    re.IGNORECASE,
)

# Extensions a part of a letter may have; everything else is refused. ``.bin`` is accepted only
# for printer settings, ``.odttf`` only for obfuscated fonts (checked with the content type).
_ALLOWED_EXT = frozenset(
    {
        ".xml",
        ".rels",
        ".vml",
        ".png",
        ".jpg",
        ".jpeg",
        ".jpe",
        ".gif",
        ".bmp",
        ".dib",
        ".tif",
        ".tiff",
        ".emf",
        ".wmf",
        ".bin",
        ".odttf",
        ".psmdcp",
    }
)
_BLOCKED_CT = re.compile(
    r"macroenabled|vbaproject|oleobject|activex|\.ole|package$|vnd\.ms-office\.vba|html|svg"
    r"|javascript|x-msdownload|executable",
    re.IGNORECASE,
)
_CT_PREFIXES = (
    "application/vnd.openxmlformats-officedocument.",
    "application/vnd.openxmlformats-package.",
    "application/vnd.ms-word.",
    "application/vnd.ms-office.drawingml.",
    "application/vnd.ms-office.chartstyle",
    "application/vnd.ms-office.chartcolorstyle",
    "image/png",
    "image/jpeg",
    "image/pjpeg",
    "image/gif",
    "image/bmp",
    "image/x-ms-bmp",
    "image/tiff",
    "image/x-emf",
    "image/x-wmf",
    "image/x-png",
)
_XML_EXT = (".xml", ".rels", ".psmdcp", ".vml")
_URL_IN_VALUE = re.compile(
    r"(?i)\b(?:https?|ftp|ftps|file|smb|gopher|ldap|jar|sftp)://[^\s\"']+"  # scheme://host
    r"|\\\\[^\s]+"  # \\server\share
    r"|(?<![:/\w])//[^\s\"'/][^\s\"']*"  # //host/path (protocol-relative)
    r"|\bvnd\.sun\.star\b[^\s\"']*"  # LibreOffice's own URL schemes (webdav, ...)
)
_SCHEMA_HOSTS = (
    "schemas.openxmlformats.org",
    "schemas.microsoft.com",
    "purl.org",
    "www.w3.org",
    "www.microsoft.com",
    "www.openxmlformats.org",
    "ns.adobe.com",
    "docs.oasis-open.org",
)

# Field codes a letter may use; any other field is refused (INCLUDETEXT, INCLUDEPICTURE, INCLUDE,
# EMBED, LINK, DDE, IMPORT, DATABASE, RD, PRINT, ... all fetch, run or send something). The code
# is the first word of the field, read as Word reads it: the text of every instruction run of the
# field joined with nothing between them, so a keyword split across runs is still seen whole.
_SAFE_FIELDS = frozenset(
    {
        "=",
        "PAGE",
        "NUMPAGES",
        "NUMWORDS",
        "NUMCHARS",
        "SECTION",
        "SECTIONPAGES",
        "DATE",
        "TIME",
        "CREATEDATE",
        "SAVEDATE",
        "PRINTDATE",
        "EDITTIME",
        "FILENAME",
        "REF",
        "PAGEREF",
        "NOTEREF",
        "STYLEREF",
        "SEQ",
        "TOC",
        "TC",
        "XE",
        "INDEX",
        "LISTNUM",
        "SYMBOL",
        "QUOTE",
        "SET",
        "IF",
        "COMPARE",
        "ADVANCE",
        "EQ",
        "FORMTEXT",
        "FORMCHECKBOX",
        "FORMDROPDOWN",
    }
)
# Fields that print a document property (core.xml title, subject, author, keywords, comments or a
# custom property). A property is hidden metadata the salary check would not otherwise see on the
# page; no offer letter needs one (AS-201), so they are refused like the fetching fields.
_PROPERTY_FIELDS = frozenset(
    {"AUTHOR", "TITLE", "SUBJECT", "KEYWORDS", "COMMENTS", "DOCPROPERTY", "INFO", "LASTSAVEDBY"}
)
_BAD_FIELD = re.compile(
    r"(?:INCLUDETEXT|INCLUDEPICTURE|INCLUDE|EMBED|LINK|DDE|DDEAUTO|IMPORT|DATABASE|MACROBUTTON"
    r"|AUTOTEXT|AUTOTEXTLIST|GOTOBUTTON|HYPERLINK|ADDIN|ASK|FILLIN|RD|PRINT|NEXT|NEXTIF|SKIPIF"
    r"|MERGEFIELD|ADDRESSBLOCK|GREETINGLINE|CITATION|BIBLIOGRAPHY)\b",
    re.IGNORECASE,
)
# Elements that embed objects or foreign content.
_BAD_ELEMENTS = frozenset(
    {
        "OLEObject",
        "control",
        "altChunk",
        "subDoc",
        "movie",
        "externalData",
        "attachedTemplate",
        # a content control bound to a property or custom XML part prints that hidden value
        "dataBinding",
    }
)
_DTD = re.compile(r"<!\s*(DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION)", re.IGNORECASE)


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


def _outside_target(target: str) -> bool:
    """A relationship target that is not a plain path inside the package: it has a scheme
    (``file:``, ``http:``, ``vnd.sun.star.webdav:`` ...), is protocol-relative (``//host``) or uses
    a backslash (UNC path). Read raw and percent-decoded, with spaces and control characters
    dropped, because a converter may do any of those before it fetches."""
    for form in (target, unquote(target)):
        text = re.sub(r"[\x00-\x20\x7f]", "", form)
        if ":" in text.split("/", 1)[0] or text.startswith("//") or "\\" in text:
            return True
    return False


def _ext(name: str) -> str:
    """The extension with its dot, lower-case; ``.rels`` for ``_rels/.rels``."""
    base = posixpath.basename(name.lower())
    return base if base.count(".") == 1 and base.startswith(".") else posixpath.splitext(base)[1]


def _ln(element) -> str:
    """The local name of an element or attribute (namespace stripped); '' for comments."""
    tag = element.tag if hasattr(element, "tag") else element
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def _parse_xml(data: bytes, name: str):
    """Decode (UTF-8 only) and parse one XML part; refuse DTDs, entities and other encodings."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or data[:4] in (
        b"\xff\xfe\x00\x00",
        b"\x00\x00\xfe\xff",
    ):
        raise _unsafe("The document contains a part that is not UTF-8 text.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _unsafe("The document contains a part that is not UTF-8 text.") from None
    if "\x00" in text or _DTD.search(text):
        raise _unsafe("The document contains entity declarations, which are not allowed.")
    try:
        tree = etree.parse(io.BytesIO(data), _parser())
    except etree.XMLSyntaxError:
        raise _unsafe("The document contains a damaged part.") from None
    info = tree.docinfo
    if info.doctype or info.internalDTD is not None or info.externalDTD is not None:
        raise _unsafe("The document contains entity declarations, which are not allowed.")
    if (info.encoding or "UTF-8").upper().replace("_", "-") not in {
        "UTF-8",
        "UTF8",
        "ASCII",
        "US-ASCII",
    }:
        raise _unsafe("The document contains a part that is not UTF-8 text.")
    return tree.getroot()


class _Package:
    """A bounded, read-only view of a .docx zip, checked as a whole before anything reads it.

    Every member must have a known extension and a content type from ``[Content_Types].xml`` that is
    a Word-document type; the main part must be ``word/document.xml`` (found through the package
    relationships); every other part must be reachable through some relationship (a part nothing
    points at is a decoy). Reads are size-capped whatever the zip headers claim.
    """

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
        infos = [i for i in self.zip.infolist() if not i.filename.endswith("/")]
        if len(self.zip.infolist()) > MAX_ENTRIES:
            raise _unsafe("The document has too many parts to be a normal letter.")
        total = 0
        names: dict[str, str] = {}  # lower-case name -> real name
        for info in infos:
            name = info.filename
            if name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/"):
                raise _unsafe("The document contains a part with an unsafe name.")
            if "\\" in name or "\x00" in name:
                raise _unsafe("The document contains a part with an unsafe name.")
            if name.lower() in names:
                raise _unsafe("The document contains duplicate parts.")
            names[name.lower()] = name
            if info.flag_bits & 0x1:
                raise _unsafe("Password-protected documents are not accepted.")
            total += info.file_size
            if total > MAX_UNCOMPRESSED_BYTES:
                raise _unsafe("The document expands to far more than a normal letter.")
            if info.file_size > 1024 * 1024 and info.compress_size * MAX_RATIO < info.file_size:
                raise _unsafe("The document looks like a decompression bomb.")
        self.lower = names
        self.names = set(names.values())
        self.budget = MAX_UNCOMPRESSED_BYTES
        if "[content_types].xml" not in names:
            raise _unsafe("This is not a valid Word (.docx) file.")
        self.types = self._content_types()
        self._check_parts()
        self._check_structure()

    # -- reading ---------------------------------------------------------------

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

    def xml(self, name: str):
        return _parse_xml(self.read(name), name)

    # -- content types and allow-lists ----------------------------------------

    def _content_types(self) -> dict[str, str]:
        root = self.xml(self.lower["[content_types].xml"])
        defaults: dict[str, str] = {}
        overrides: dict[str, str] = {}
        for item in root:
            kind = _ln(item)
            if kind == "Default":
                defaults[(item.get("Extension") or "").lower().lstrip(".")] = (
                    item.get("ContentType") or ""
                )
            elif kind == "Override":
                overrides[(item.get("PartName") or "").lstrip("/").lower()] = (
                    item.get("ContentType") or ""
                )
        types: dict[str, str] = {}
        for lower, name in self.lower.items():
            if lower == "[content_types].xml":
                continue
            ext = _ext(lower).lstrip(".")
            ctype = overrides.get(lower) or defaults.get(ext)
            if not ctype:
                raise _unsafe(f"The document has a part with no known type ({name}).")
            types[name] = ctype
        return types

    def _check_parts(self) -> None:
        for name, ctype in self.types.items():
            ext = _ext(name)
            lowered = ctype.lower()
            if _BLOCKED_CT.search(lowered):
                raise _unsafe(
                    "The document contains a macro, an embedded object or active content."
                )
            if _BAD_NAME.search(name):
                raise _unsafe(
                    "The document contains a macro or an embedded object, which is not allowed."
                )
            if ext not in _ALLOWED_EXT:
                raise _unsafe(f"The document has a part of an unexpected kind ({name}).")
            known = lowered.startswith(_CT_PREFIXES) or lowered in ("application/xml", "text/xml")
            if not known:
                raise _unsafe(f"The document has a part of an unknown type ({name}).")
            if ext == ".bin" and not lowered.endswith("printersettings"):
                raise _unsafe(f"The document has a part of an unexpected kind ({name}).")
            if ext == ".odttf" and not lowered.endswith("obfuscatedfont"):
                raise _unsafe(f"The document has a part of an unexpected kind ({name}).")

    def is_xml(self, name: str) -> bool:
        return name.lower().endswith(_XML_EXT) or self.types.get(name, "").lower().endswith("+xml")

    # -- structure: main part and relationships --------------------------------

    def _rels(self) -> dict[str, list[tuple[str, str, str]]]:
        """{source part ('' = package): [(type, target part, mode)]} from every .rels member."""
        out: dict[str, list[tuple[str, str, str]]] = {}
        for name in sorted(self.names):
            if not name.lower().endswith(".rels"):
                continue
            folder, base = posixpath.split(name)
            if posixpath.basename(folder) != "_rels" or not base.lower().endswith(".rels"):
                raise _unsafe("The document has a relationships part in the wrong place.")
            owner_dir = posixpath.dirname(folder)
            source = posixpath.join(owner_dir, base[: -len(".rels")]) if base != ".rels" else ""
            if source and source.lower() not in self.lower:
                raise _unsafe("The document has relationships for a part that is not there.")
            items = []
            for rel in self.xml(name).iter(f"{{{REL}}}Relationship"):
                mode = (rel.get("TargetMode") or "").strip().lower()
                rtype = (rel.get("Type") or "").lower()
                target = rel.get("Target") or ""
                if mode == "external" or _outside_target(target):
                    raise _unsafe(
                        "The document links to something outside itself (a web address, file or "
                        "template). Remove the link and upload it again."
                    )
                if any(rtype.endswith(bad) for bad in _BAD_REL_TYPES):
                    raise _unsafe(
                        "The document contains an embedded object, macro or linked content, "
                        "which is not allowed."
                    )
                if target.startswith("/"):
                    resolved = target.lstrip("/")
                else:
                    resolved = posixpath.normpath(posixpath.join(owner_dir, target))
                items.append((rtype, resolved, mode))
                if len(items) > MAX_PARTS_PER_RELS:
                    raise _unsafe("The document has too many relationships.")
            out[source] = items
        return out

    def _check_structure(self) -> None:
        rels = self._rels()
        root_rels = rels.get("", [])
        mains = [t for rtype, t, _m in root_rels if rtype.endswith(OFFICE_DOC_REL)]
        if len(mains) != 1 or mains[0].lower() != "word/document.xml":
            raise _unsafe(
                "This is not a valid Word (.docx) file (its main part is not word/document.xml)."
            )
        main_name = self.lower.get("word/document.xml")
        if main_name is None or self.types.get(main_name, "").lower() != MAIN_CT:
            raise _unsafe(
                "This is not a valid Word (.docx) file (its main part is not a document)."
            )
        referenced = {t.lower() for items in rels.values() for _r, t, _m in items}
        for name in self.names:
            lowered = name.lower()
            if lowered == "[content_types].xml" or lowered.endswith(".rels"):
                continue
            if lowered not in referenced:
                raise _unsafe(f"The document contains a part nothing refers to ({name}).")
        self.main = main_name
        self.rels = rels

    def xml_names(self) -> list[str]:
        return sorted(n for n in self.names if self.is_xml(n) and not n.lower().endswith(".rels"))

    def close(self) -> None:
        self.zip.close()


# --- scanning one XML part ----------------------------------------------------------------------


def _check_field(buffer: str) -> None:
    code = buffer.strip()
    if not code:
        return
    first = re.match(r"(?:\\\*\s*)?([A-Za-z]+|=)", code)
    word = first.group(1).upper() if first else ""
    if word in _PROPERTY_FIELDS:
        raise _unsafe(
            "The document contains a field that prints a document property (for example TITLE, "
            "SUBJECT, AUTHOR, KEYWORDS, COMMENTS or DOCPROPERTY). Remove it and upload again."
        )
    if word not in _SAFE_FIELDS or _BAD_FIELD.search(code):
        raise _unsafe(
            "The document contains a field that fetches, includes or runs other content "
            "(for example INCLUDETEXT, INCLUDEPICTURE, LINK or EMBED). Remove it and upload again."
        )


def _check_fields(root) -> None:
    """Read fields as Word does: between ``begin`` and ``end`` the instruction text of all runs is
    joined with nothing between them (nested fields are separate), so a keyword split across runs
    is seen whole."""
    stack: list[list[str]] = []
    for element in root.iter():
        kind = _ln(element)
        if kind == "fldChar":
            mark = next((v for k, v in element.attrib.items() if _ln(k) == "fldCharType"), "")
            if mark == "begin":
                stack.append([])
            elif mark == "end" and stack:
                _check_field("".join(stack.pop()))
        elif kind == "instrText":
            if stack:
                stack[-1].append(element.text or "")
            else:
                _check_field(element.text or "")
        elif kind == "fldSimple":
            _check_field(next((v for k, v in element.attrib.items() if _ln(k) == "instr"), ""))
    for left in stack:
        _check_field("".join(left))


def _url_allowed(url: str) -> bool:
    host = re.sub(r"^[a-z]+://", "", url, flags=re.IGNORECASE).split("/")[0].lower()
    return url.lower().startswith(("http://", "https://")) and host in _SCHEMA_HOSTS


def _check_part_xml(root) -> None:
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if _ln(element) in _BAD_ELEMENTS:
            raise _unsafe(
                "The document contains an embedded object or linked content, which is not allowed."
            )
        for value in element.attrib.values():
            for match in _URL_IN_VALUE.finditer(value):
                if not _url_allowed(match.group(0)):
                    raise _unsafe(
                        "The document refers to something outside itself (a web address or "
                        "file). Remove it and upload it again."
                    )
    _check_fields(root)


def _check_rels_urls(root) -> None:
    """The URL scan of ``_check_part_xml`` on a relationships part, leaving out ``Type`` (a label
    the converter never fetches, and a few real ones name hosts that are not on the schema list)."""
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        for key, value in element.attrib.items():
            if _ln(key) == "Type":
                continue
            for match in _URL_IN_VALUE.finditer(value):
                if not _url_allowed(match.group(0)):
                    raise _unsafe(
                        "The document refers to something outside itself (a web address or "
                        "file). Remove it and upload it again."
                    )


def check_docx_safe(docx: bytes) -> None:
    """Refuse a document that could make the converter fetch or run something (SSRF, macros).

    Raises ``ValidationFailed(code="DOCX_UNSAFE")`` for: a damaged or oversized archive (caps on
    size, entry count and expansion ratio); a package that is not a plain Word document (unknown
    extensions or content types, a main part other than ``word/document.xml``, parts nothing refers
    to); external relationships and macro, OLE, ActiveX and linked-content relationships; URLs or
    UNC paths in any attribute; fields other than a short allow-list (INCLUDETEXT, INCLUDEPICTURE,
    INCLUDE, EMBED, LINK ... are refused, however the keyword is split across runs); and DOCTYPE,
    ENTITY or non-UTF-8 XML in any part. Every XML part is inspected, whatever its name.
    """
    package = _Package(docx)
    try:
        for name in sorted(n for n in package.names if n.lower().endswith(".rels")):
            _check_rels_urls(package.xml(name))
        for name in package.xml_names():
            if name.lower().endswith(".vml"):
                _check_vml(package.read(name))
                continue
            _check_part_xml(package.xml(name))
    finally:
        package.close()


def _check_vml(data: bytes) -> None:
    """Legacy drawings are not always well-formed XML: scan them as text instead."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _unsafe("The document contains a part that is not UTF-8 text.") from None
    if _DTD.search(text) or re.search(r"OLEObject|INCLUDE|<[a-z]+:control", text, re.IGNORECASE):
        raise _unsafe("The document contains an embedded object or linked content.")
    for match in _URL_IN_VALUE.finditer(text):
        if not _url_allowed(match.group(0)):
            raise _unsafe(
                "The document refers to something outside itself (a web address or file)."
            )


# --- text -----------------------------------------------------------------------------------------


def _sym_text(element) -> str:
    raw = next((v for k, v in element.attrib.items() if _ln(k) == "char"), "")
    try:
        code = int(raw, 16)
    except ValueError:
        return ""
    # Symbol-font characters live at U+F0xx: show both the private-use form and the plain one.
    out = chr(code)
    if 0xF020 <= code <= 0xF0FF:
        out += chr(code - 0xF000)
    return out


def _paragraph_text(paragraph) -> str:
    out: list[str] = []

    def walk(element) -> None:
        for child in element:
            kind = _ln(child)
            if not kind:
                continue
            if kind == "p":  # a paragraph inside a text box: visited as its own paragraph
                continue
            if kind in ("t", "delText", "instrText"):
                out.append(child.text or "")
            elif kind == "sym":
                out.append(_sym_text(child))
            elif kind in ("tab", "br", "cr"):
                out.append(" ")
            elif kind == "noBreakHyphen":
                out.append("-")
            elif kind == "textpath":  # WordArt
                out.append(next((v for k, v in child.attrib.items() if _ln(k) == "string"), ""))
                walk(child)
            else:
                walk(child)

    walk(paragraph)
    return "".join(out)


def _tidy(text: str) -> str:
    return re.sub(r"[  ]+", " ", text).strip()


def _loose_text(root) -> list[str]:
    """Text that is not inside any paragraph (chart values, properties, custom XML) and the
    WordArt strings found anywhere."""
    out: list[str] = []

    def walk(element, in_p: bool) -> None:
        for child in element:
            kind = _ln(child)
            if not kind:
                continue
            here = in_p or kind == "p"
            if kind == "textpath":
                out.append(next((v for k, v in child.attrib.items() if _ln(k) == "string"), ""))
            if not here and (child.text or "").strip() and len(child) == 0:
                out.append(child.text or "")
            walk(child, here)

    walk(root, False)
    return out


def _is_custom_xml(name: str, ctype: str) -> bool:
    return name.lower().startswith("customxml/") or ctype in ("application/xml", "text/xml")


def docx_text(docx: bytes, *, include_properties: bool = True) -> list[str]:
    """The text of the document, one string per non-blank paragraph, from every XML part of the
    package whatever its name: body, tables, text boxes (Word and DrawingML), headers, footers,
    footnotes, endnotes, comments, charts and diagrams. Deleted (tracked) text, field
    instructions, symbol characters (``w:sym``) and WordArt strings are included on purpose, so
    none of them can carry words past a check. The main document comes first.

    ``include_properties`` (the default, which every check must keep) adds the values of the
    document properties (core, extended, custom) and of custom XML parts, one string per value,
    after the document text. They are hidden, but merge fields are filled into them and a field or
    data-bound control can print them (AS-201). Pass ``False`` for the paragraph text alone."""
    package = _Package(docx)
    lines: list[str] = []
    try:
        names = package.xml_names()
        names.sort(key=lambda n: (n != package.main, n))
        for name in names:
            root = package.xml(name)
            for paragraph in root.iter():
                if _ln(paragraph) == "p":
                    text = _tidy(_paragraph_text(paragraph))
                    if text:
                        lines.append(text)
            # Chart values and diagram text sit outside paragraphs. So do the values of the
            # document properties (core, extended, custom) and custom XML: they are hidden, but a
            # field or a data-bound control can print them and merge fields are filled into
            # them, so they are checked as text too (AS-201).
            kind = package.types.get(name, "").lower()
            hidden = "properties" in kind or _is_custom_xml(name, kind)
            if "drawingml" in kind or (include_properties and hidden):
                lines.extend(t for t in (_tidy(x) for x in _loose_text(root)) if t)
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
