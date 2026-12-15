"""Allow-list HTML sanitiser with named policies (security guide section 8, OWASP A03).

One parser, two policies:

* ``EMAIL_POLICY``: email templates. Staff write them but every mail client and the staff preview
  read them, so only p, br, strong, em, ul, ol, li, a[href] and basic tables are kept.
  ``{{ name }}`` placeholders can be set aside while a template is saved (``placeholders=True``).
* ``JOB_TEXT_POLICY``: the job description, responsibilities and requirements (a rich-text editor
  writes them, the careers site and the builder preview render them). Only p, br, strong, em, u,
  h3, h4, ul, ol, li and a[href] survive. No images, tables, styles, classes or ids.

For both: scripts, styles, frames, forms, svg/math and the like are removed together with what is
inside them; every other unknown tag is dropped and its text stays; no attribute except the ones in
the policy; links keep only ``http``, ``https`` and ``mailto`` addresses; comments and
declarations go. Output text is always escaped, so the result is safe to render as HTML.

The client mirrors ``JOB_TEXT_POLICY`` in DOMPurify (``rich-text/sanitize.ts``, unit U48); the
table in ``hrms-docs/build/plans/V1.6-BUILD-PLAN.md`` and the shared vector table are what keeps the
two in step.

``html_to_text`` and ``is_blank_html`` read the saved HTML back (character limits, careers summary,
"is this field empty?", the reverse data migration).
"""

from __future__ import annotations

import html
import re
import threading
from collections import Counter, OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser

VOID_TAGS = frozenset({"br"})
# These are removed together with everything inside them.
DROP_WITH_CONTENT = frozenset(
    {
        "script", "style", "iframe", "frame", "frameset", "object", "embed", "applet", "svg",
        "math",
        "template", "noscript", "head", "title", "textarea", "select", "option", "button",
        "form", "input", "link", "meta", "base", "audio", "video", "canvas", "xml",
    }
)  # fmt: skip
SAFE_SCHEMES = ("http://", "https://", "mailto:")

# Block-level tags that a policy does not keep. Their text is kept but must not run into the
# text next to it ("<h1>Title</h1>text" must not become "Titletext"), so a space is put there.
BLOCK_TAGS = frozenset(
    {
        "div", "section", "article", "header", "footer", "main", "nav", "aside", "blockquote",
        "pre", "h1", "h2", "h5", "h6", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "dl",
        "dt", "dd", "figure", "figcaption", "address", "hr", "menu", "dir", "center", "fieldset",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Policy:
    """What a sanitised document may contain."""

    name: str
    tags: frozenset[str]
    attrs: Mapping[str, frozenset[str]] = field(default_factory=dict)
    schemes: tuple[str, ...] = SAFE_SCHEMES
    # Dropped block tags that leave a space behind (see BLOCK_TAGS); empty = nothing added.
    separators: frozenset[str] = frozenset()
    # Deepest nesting of kept tags. Tags beyond it are dropped (their text stays). None = no limit.
    max_depth: int | None = None
    # Longest raw input that is parsed at all, in characters (see ``check_markup``).
    max_input: int = 300_000


EMAIL_POLICY = Policy(
    name="email",
    tags=frozenset(
        {
            "p", "br", "strong", "em", "ul", "ol", "li", "a",
            "table", "thead", "tbody", "tr", "th", "td",
        }  # fmt: skip
    ),
    attrs={
        "a": frozenset({"href"}),
        "th": frozenset({"colspan", "rowspan"}),
        "td": frozenset({"colspan", "rowspan"}),
    },
)

JOB_TEXT_POLICY = Policy(
    name="job_text",
    tags=frozenset({"p", "br", "strong", "em", "u", "h3", "h4", "ul", "ol", "li", "a"}),
    attrs={"a": frozenset({"href"})},
    schemes=SAFE_SCHEMES,
    separators=BLOCK_TAGS,
    max_depth=12,
    max_input=60_000,  # the stored-HTML cap of the job texts (update_job.MAX_HTML)
)

_FLOW_TAGS = JOB_TEXT_POLICY.tags - {"br", "strong", "em", "u", "a"}  # tags that start/end a block

# Kept for the callers that read the email tag list directly.
ALLOWED_TAGS = EMAIL_POLICY.tags
ALLOWED_ATTRS = EMAIL_POLICY.attrs

_PLACEHOLDER_TOKEN = re.compile(r"\{\{\s*[a-z_]+\s*\}\}")  # the only template syntax there is
_PLACEHOLDER = re.compile("\ue000(\\d+)\ue001")
_PURE_VARIABLE = re.compile(r"^\{\{\s*[a-z_]+\s*\}\}$")
_CONTROL = re.compile(r"[\x00-\x20\x7f-\x9f\u200b-\u200f\u2028\u2029\ufeff]")
_ENTITY = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,31}$")
_CHARREF = re.compile(r"^(?:[0-9]{1,7}|[xX][0-9a-fA-F]{1,6})$")
# Characters that make a field look filled without showing anything.
_INVISIBLE = re.compile(r"[\s\u200b-\u200f\u2028\u2029\u2060\ufeff]+")


def _safe_href(value: str, tokens: list[str], schemes: tuple[str, ...]) -> str | None:
    """The link as it may be kept, or None to drop it."""
    restored = _PLACEHOLDER.sub(lambda m: tokens[int(m.group(1))], value).strip()
    if tokens and _PURE_VARIABLE.match(restored):  # only a placeholder set aside on save
        return restored
    if "\ue000" in value:  # a merge field mixed with other text could build any scheme
        return None
    compact = _CONTROL.sub("", value).lower()
    if compact.startswith(schemes) and not any(ch in value for ch in "\x00\r\n"):
        return value.strip()
    return None


class _Sanitizer(HTMLParser):
    def __init__(self, tokens: list[str], policy: Policy) -> None:
        super().__init__(convert_charrefs=False)
        self.tokens = tokens
        self.policy = policy
        self.out: list[str] = []
        self.open: list[str] = []
        self.too_deep: Counter[str] = Counter()  # kept-tag names dropped for nesting too deep
        self.skipping: str | None = None
        self.skip_depth = 0

    # --- tags ---
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.skipping:
            if tag == self.skipping:
                self.skip_depth += 1
            return
        if tag in DROP_WITH_CONTENT:
            self.skipping, self.skip_depth = tag, 1
            return
        if tag not in self.policy.tags:
            if tag in self.policy.separators:
                self.out.append(" ")
            return  # unknown tag: dropped, its text stays
        limit = self.policy.max_depth
        if tag not in VOID_TAGS and limit is not None and len(self.open) >= limit:
            self.too_deep[tag] += 1
            return
        parts = [tag]
        for name, value in attrs:
            name = name.lower()
            if name not in self.policy.attrs.get(tag, frozenset()) or value is None:
                continue
            if name == "href":
                safe = _safe_href(value, self.tokens, self.policy.schemes)
                if safe is None:
                    continue
                parts.append(f'href="{html.escape(safe, quote=True)}"')
            elif value.isdigit() and 1 <= int(value) <= 20:  # colspan / rowspan
                parts.append(f'{name}="{int(value)}"')
        self.out.append("<" + " ".join(parts) + ">")
        if tag not in VOID_TAGS:
            self.open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.skipping:
            return
        if tag in DROP_WITH_CONTENT:
            return  # self-closing: nothing inside to drop
        self.handle_starttag(tag, attrs)
        if tag in self.policy.tags and tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.skipping:
            if tag == self.skipping:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.skipping = None
            return
        if tag not in self.policy.tags:
            if tag in self.policy.separators:
                self.out.append(" ")
            return
        if self.too_deep[tag] > 0:
            self.too_deep[tag] -= 1
            return
        if tag in VOID_TAGS or tag not in self.open:
            return
        while self.open:
            top = self.open.pop()
            self.out.append(f"</{top}>")
            if top == tag:
                break

    # --- text ---
    def handle_data(self, data: str) -> None:
        if not self.skipping:
            self.out.append(html.escape(data, quote=False))

    def handle_entityref(self, name: str) -> None:
        if self.skipping:
            return
        self.out.append(f"&{name};" if _ENTITY.match(name) else html.escape(f"&{name};"))

    def handle_charref(self, name: str) -> None:
        if self.skipping:
            return
        self.out.append(f"&#{name};" if _CHARREF.match(name) else html.escape(f"&#{name};"))

    def handle_comment(self, data: str) -> None:  # comments (and conditional comments) go
        return

    def handle_decl(self, decl: str) -> None:
        return

    def handle_pi(self, data: str) -> None:
        return

    def unknown_decl(self, data: str) -> None:
        return

    def finish(self) -> str:
        while self.open:
            self.out.append(f"</{self.open.pop()}>")
        return "".join(self.out)


def _clean_input(source: str | None) -> str:
    """Text the database and the parser can take: no private-use markers (they carry the
    placeholders), no NUL (PostgreSQL refuses it) and no lone surrogates (they cannot be
    encoded)."""
    text = (source or "").replace("\ue000", "").replace("\ue001", "").replace("\x00", "")
    return text.encode("utf-8", "ignore").decode("utf-8")


class MarkupTooComplex(ValueError):
    """The input is too long, or so full of unfinished tags, that parsing it could take a worker
    minutes. ``str(error)`` is a sentence a user can read."""


# Python's ``html.parser`` re-scans the rest of the text for every tag that never finishes, so a
# few thousand repeats of ``<p `` or ``<a href='`` cost seconds, tens of thousands cost minutes
# (the CVE-2025-6069 class of problem; patch levels before the fix are slower still). Rather than
# trust the interpreter's patch level, text is checked in one linear pass before it is parsed.
MAX_BROKEN_STARTS = 8  # "<" that opens a tag, comment or declaration that never reaches its ">"
_ANGLES = re.compile(r"[<>]")
_TAG_START = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ/!?")


def complexity_problem(text: str, policy: Policy) -> str | None:
    """Why ``text`` must not be handed to the parser, or None. One pass, linear in ``len(text)``.

    Ordinary text, editor output and hand-written email HTML never trip it: a tag opens with ``<``
    and reaches its ``>`` before the next ``<``. A real document has no or only a few stray ``<``
    (a plain-text writer typing "a<b"); eight is more than any human text needs.
    """
    if len(text) > policy.max_input:
        return "This text has too much formatting; simplify it."
    broken = 0
    pending = False  # a tag-like "<" still waiting for its ">"
    for match in _ANGLES.finditer(text):
        if match.group() == "<":
            if pending:
                broken += 1
                if broken > MAX_BROKEN_STARTS:
                    return "This text has too much broken formatting."
            following = text[match.end() : match.end() + 1]
            pending = bool(following) and following in _TAG_START
        else:
            pending = False
    if pending:
        broken += 1
    if broken > MAX_BROKEN_STARTS:
        return "This text has too much broken formatting."
    return None


def check_markup(source: str | None, policy: Policy = EMAIL_POLICY) -> None:
    """Raise ``MarkupTooComplex`` when ``source`` is not safe to parse (see above). Writers call
    this before saving to give a clear error; ``sanitize_html`` and ``html_to_text`` also guard
    themselves, so a stored value can never make a read hang."""
    problem = complexity_problem(_clean_input(source), policy)
    if problem:
        raise MarkupTooComplex(problem)


def sanitize_html(
    source: str | None, *, placeholders: bool = False, policy: Policy = EMAIL_POLICY
) -> str:
    """Return ``source`` reduced to ``policy``.

    ``placeholders=True`` (a template being saved) sets ``{{ name }}`` placeholders aside so they
    survive, and lets a link point at a bare placeholder. Otherwise (rendered output, stored
    bodies) nothing is special: ``{{ ... }}`` is plain text and is escaped like any other text.
    """
    text = _clean_input(source)
    if complexity_problem(text, policy):
        # Not parsed. What is returned is the text itself, escaped, so it shows as text and can
        # never be markup (the writers refuse such input with ``check_markup`` before this).
        return html.escape(text[: policy.max_input], quote=False)
    tokens: list[str] = []

    def stash(match: re.Match) -> str:
        tokens.append(match.group(0))
        return f"\ue000{len(tokens) - 1}\ue001"

    parser = _Sanitizer(tokens, policy)
    parser.feed(_PLACEHOLDER_TOKEN.sub(stash, text) if placeholders else text)
    parser.close()
    cleaned = parser.finish()
    return _PLACEHOLDER.sub(lambda m: tokens[int(m.group(1))], cleaned)


# Cleaning a long text costs real time (tens of milliseconds for a typical post, a lot more for a
# 60 000 character one) and the same stored values are read again and again, by every visitor of a
# careers page. So the texts that this process has already cleaned are remembered: the result for
# an input, and every result for itself (what the save path stored is clean by construction, so
# the first read of it costs nothing). Per process, bounded by entries and by characters. Nothing
# is trusted without having been cleaned once: an input that was never seen is always cleaned.
_CLEAN_MAX_ENTRIES = 256
_CLEAN_MAX_CHARS = 2_000_000
_clean_cache: OrderedDict[str, str] = OrderedDict()
_clean_chars = 0
_clean_lock = threading.Lock()


def _remember_clean(source: str, cleaned: str) -> None:
    global _clean_chars
    if len(source) > JOB_TEXT_POLICY.max_input:
        return
    with _clean_lock:
        for key in {source, cleaned}:  # a cleaned text is its own clean form
            if key not in _clean_cache:
                _clean_cache[key] = cleaned
                _clean_chars += len(key)
        while _clean_cache and (
            len(_clean_cache) > _CLEAN_MAX_ENTRIES or _clean_chars > _CLEAN_MAX_CHARS
        ):
            old, _ = _clean_cache.popitem(last=False)
            _clean_chars -= len(old)


def sanitize_job_text(source: str | None) -> str:
    """A job description, responsibilities or requirements as it may be stored. An empty result
    (no visible text, e.g. ``<p></p>``) is ``""``. Input that ``check_markup`` refuses comes back
    as escaped text (writers call ``check_markup`` first and answer with an error instead)."""
    text = source or ""
    with _clean_lock:
        hit = _clean_cache.get(text)
        if hit is not None:
            _clean_cache.move_to_end(text)
            return hit
    cleaned = sanitize_html(text, policy=JOB_TEXT_POLICY)
    cleaned = "" if is_blank_html(cleaned) else cleaned.strip()
    _remember_clean(text, cleaned)
    return cleaned


# --- reading the HTML back -------------------------------------------------------------------


class _TextExtractor(HTMLParser):
    """Block-aware text: paragraphs and headings are separated by a blank line, list items by a
    line break, ``<br>`` is a line break. Scripts and styles contribute nothing."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self.buf: list[str] = []
        self.li_depth = 0
        self.skipping: str | None = None
        self.skip_depth = 0

    def _flush(self) -> None:
        text = "".join(self.buf).strip("\n")
        self.buf = []
        if _INVISIBLE.sub("", text):
            self.blocks.append(("li" if self.li_depth else "p", text))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skipping:
            if tag == self.skipping:
                self.skip_depth += 1
            return
        if tag in DROP_WITH_CONTENT:
            self.skipping, self.skip_depth = tag, 1
            return
        if tag == "br":
            self.buf.append("\n")
        elif tag in _FLOW_TAGS or tag in BLOCK_TAGS:
            self._flush()
            if tag == "li":
                self.li_depth += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.skipping and tag not in DROP_WITH_CONTENT:
            self.handle_starttag(tag, attrs)
            if tag != "br":
                self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if self.skipping:
            if tag == self.skipping:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.skipping = None
            return
        if tag in _FLOW_TAGS or tag in BLOCK_TAGS:
            self._flush()
            if tag == "li" and self.li_depth:
                self.li_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self.skipping:
            self.buf.append(data)

    def text(self) -> str:
        self._flush()
        parts: list[str] = []
        previous = ""
        for kind, text in self.blocks:
            if parts:
                parts.append("\n" if kind == previous == "li" else "\n\n")
            parts.append(text)
            previous = kind
        return "".join(parts)


def html_to_text(source: str | None) -> str:
    """The visible text of ``source``. Safe on any input (it never evaluates markup)."""
    text = _clean_input(source)
    if complexity_problem(text, EMAIL_POLICY):  # unparsed: the text as it is (it is plain text)
        return text[: EMAIL_POLICY.max_input]
    parser = _TextExtractor()
    parser.feed(text)
    parser.close()
    return parser.text()


def is_blank_html(source: str | None) -> bool:
    """True when ``source`` shows no text: empty, whitespace, ``<p></p>``, ``<p><br></p>``,
    non-breaking spaces and zero-width characters only."""
    return not _INVISIBLE.sub("", html_to_text(source))


def text_to_html(text: str | None) -> str:
    """Plain text as escaped paragraphs: a blank line starts a paragraph, a single line break
    becomes ``<br>``. Empty text stays empty. ``html_to_text`` reads it back."""
    normal = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not _INVISIBLE.sub("", normal):  # nothing visible (e.g. zero-width characters only)
        return ""
    paragraphs = re.split(r"\n[ \t]*\n+", normal)
    return "".join(
        "<p>" + "<br>".join(html.escape(line, quote=False) for line in para.strip("\n").split("\n"))
        + "</p>"
        for para in paragraphs
        if _INVISIBLE.sub("", para)
    )
