"""Allow-list HTML sanitiser with named policies (security guide section 8, OWASP A03).

The tokeniser is ``nh3`` (the Rust *ammonia* crate, which parses like a browser and runs in time
linear in the input); this module adds the policies, the ``{{ name }}`` placeholders of email
templates, size limits and the text readers around it. Two policies:

* ``EMAIL_POLICY``: email templates. Staff write them but every mail client and the staff preview
  read them, so only p, br, strong, em, ul, ol, li, a[href] and basic tables are kept.
  ``{{ name }}`` placeholders can be set aside while a template is saved (``placeholders=True``).
* ``JOB_TEXT_POLICY``: the job description, responsibilities and requirements (a rich-text editor
  writes them, the careers site and the builder preview render them). Only p, br, strong, em, u,
  h3, h4, ul, ol, li and a[href] survive. No images, tables, styles, classes or ids.

For both: scripts, styles, frames, forms, svg/math and the like are removed together with what is
inside them; every other unknown tag is dropped and its text stays; no attribute except the ones in
the policy; links keep only absolute ``http``, ``https`` and ``mailto`` addresses (no relative or
protocol-relative ones); comments and declarations go. Output text is always escaped, so the result
is safe to render as HTML. The output is what a browser would build from the input (``<li>`` that
is never closed is closed, a stray ``</p>`` becomes an empty paragraph), and cleaning it again
changes nothing.

Why not the standard library's ``html.parser`` (used until C5): it re-scans the rest of the text
for every tag, quoted attribute or comment that never finishes, so 20 000 characters of ``<a ``
took 74 s and no cheap pre-check could tell harmful input from ordinary input reliably.

Limits that stay, because they are cheap and exact: the raw input length (``Policy.max_input``),
and a cap on how many nesting-prone block tags (lists, ``div`` and similar) one text may hold,
since ``html5ever`` scans its stack of open elements for each of them. The tests run every
pathological pattern at the largest size and each must finish in well under a second.

The client mirrors ``JOB_TEXT_POLICY`` in DOMPurify (``rich-text/sanitize.ts``, unit U48); the
shared vector table (``core/tests/data/job_text_xss_vectors.json``) keeps the two in step.

``html_to_text`` and ``is_blank_html`` read the saved HTML back (character limits, careers summary,
"is this field empty?", the reverse data migration) with ``nh3`` and a scan of its well-formed
output. Nothing here uses ``html.parser`` or Django's ``strip_tags``.
"""

from __future__ import annotations

import html
import re
import secrets
import threading
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field

import nh3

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
_URL_SCHEMES = frozenset(s.rstrip(":/") for s in SAFE_SCHEMES)

# Block-level tags that a policy does not keep. Their text is kept but must not run into the
# text next to it ("<h1>Title</h1>text" must not become "Titletext"), so a space is put there.
BLOCK_TAGS = frozenset(
    {
        "div", "section", "article", "header", "footer", "main", "nav", "aside", "blockquote",
        "pre", "h1", "h2", "h5", "h6", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "dl",
        "dt", "dd", "figure", "figcaption", "address", "hr", "menu", "dir", "center", "fieldset",
    }
)  # fmt: skip

# Elements for which the browser's tree builder scans its whole stack of open elements, so a deep
# pile of them costs time quadratic in the depth (measured with nh3 0.3.8: 15 000 nested <ul>
# take 1 s, 60 000 take 21 s). A text may hold only so many of them; counting the literal
# "<name" in the raw text cannot be dodged by quoting or comments (an element cannot open
# without those characters), it can only over-count.
_NESTING_PRONE = re.compile(
    r"<(?:ul|ol|dl|dir|menu|div|nav|main|header|footer|aside|article|section|figure|figcaption"
    r"|fieldset|center|dialog|details|summary|search|hgroup|address|blockquote|pre|listing|xmp"
    r"|rb|rp|rt|rtc|dd|dt)",
    re.IGNORECASE,
)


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
    # Longest raw input that is parsed at all, in characters.
    max_input: int = 200_000  # the cap of a rendered message (200 KiB)
    # Most nesting-prone block tags (lists, div, ...) in one text.
    max_nesting_prone: int = 500
    # Most tags (start and end tags together) in one text. html5 tree building is quadratic in
    # the number of open elements and of end tags that match nothing, so the total is capped.
    max_tags: int = 4_000


EMAIL_POLICY = Policy(
    name="email",
    tags=frozenset(
        {
            "p", "br", "strong", "em", "ul", "ol", "li", "a",
            "table", "thead", "tbody", "tr", "th", "td",
        }
    ),  # fmt: skip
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
    max_nesting_prone=100,
    max_tags=3_000,  # about one tag in every 20 characters of a text at the cap
)

# Kept for the callers that read the email tag list directly.
ALLOWED_TAGS = EMAIL_POLICY.tags
ALLOWED_ATTRS = EMAIL_POLICY.attrs

_PLACEHOLDER_TOKEN = re.compile(r"\{\{\s*[a-z_]+\s*\}\}")  # the only template syntax there is
# Placeholders are set aside as "\ue000<nonce>_<n>\ue001" where the nonce is random for every call:
# nh3 decodes character references, so a typed "&#xe000;0&#xe001;" would otherwise turn into a
# live marker. Only markers with this call's nonce are put back.
_MARKER = re.compile("\ue000([0-9a-f]{16})_(\\d+)\ue001")
# A link that is exactly one placeholder (quoted either way, or bare). nh3 would drop it as a
# relative URL, so it is swapped for a stand-in address on the way in and back on the way out.
_PLACEHOLDER_HREF = re.compile(
    "(?i)\\bhref\\s*=\\s*(?:\"(\ue000[0-9a-f]{16}_\\d+\ue001)\"|'(\ue000[0-9a-f]{16}_\\d+\ue001)'"
    "|(\ue000[0-9a-f]{16}_\\d+\ue001)(?=[\\s>/]))"
)
_STAND_IN = "https://placeholder.invalid/"
_STAND_IN_RE = re.compile(r"https://placeholder\.invalid/([0-9a-f]{16})/(\d+)")
_TAG_START = re.compile(r"<[A-Za-z]")
_TAG_END = re.compile(r"</")
# An "&" that does not start a complete character reference. nh3 takes time quadratic in a long run
# of bare "&" (300 000 of them: 3 s), so each is swapped for a private-use character before nh3
# sees it and written as "&amp;" afterwards: the text comes out the same ("R&D" stays "R&amp;D")
# and a legacy "&amp" without its ";" is shown as typed. (Same length going in, so no blow-up.)
_AMP = "\ue002"
_BARE_AMPERSAND = re.compile(
    r"&(?!(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});)"
)
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
# Characters that make a field look filled without showing anything.
_INVISIBLE = re.compile(r"[\s\u200b-\u200f\u2028\u2029\u2060\ufeff]+")
_TAG = re.compile(r"<(/?)([a-z0-9]+)[^<>]*>")  # a tag of nh3's well-formed output
_TAGLIKE = re.compile(r"<[^<>]*>")  # anything that looks like a tag (for text we will not parse)
_TAG_NAMES = re.compile(r"<(/?)([a-z0-9]+)[^<>]*>")  # same, read with findall


class MarkupTooComplex(ValueError):
    """The input is too long, holds too many nesting-prone tags, or could not be parsed.
    ``str(error)`` is a sentence a user can read."""


TOO_MUCH_FORMATTING = "This text has too much formatting; simplify it."


def complexity_problem(text: str, policy: Policy) -> str | None:
    """Why ``text`` must not be handed to the sanitiser, or None. Linear in ``len(text)``."""
    if len(text) > policy.max_input:
        return TOO_MUCH_FORMATTING
    if len(_NESTING_PRONE.findall(text)) > policy.max_nesting_prone:
        return TOO_MUCH_FORMATTING
    # Start tags and end tags are counted apart: well-formed text has as many of each, and the
    # cleaned form of an accepted text (which closes what was left open) must be accepted again.
    if max(len(_TAG_START.findall(text)), len(_TAG_END.findall(text))) > policy.max_tags:
        return TOO_MUCH_FORMATTING
    return None


def _clean_input(source: str | None) -> str:
    """Text the database and the parser can take: no private-use markers (they carry the
    placeholders), no NUL (PostgreSQL refuses it) and no lone surrogates (they cannot be
    encoded)."""
    text = (source or "").replace("\x00", "")
    for marker in ("\ue000", "\ue001", _AMP):
        text = text.replace(marker, "")
    return text.encode("utf-8", "ignore").decode("utf-8")


def check_markup(source: str | None, policy: Policy = EMAIL_POLICY) -> None:
    """Raise ``MarkupTooComplex`` when ``source`` is over the policy's limits. Writers call this
    (or ``sanitize_html(..., strict=True)``) to give a clear error; ``sanitize_html`` and
    ``html_to_text`` also guard themselves, so a stored value can never make a read slow."""
    problem = complexity_problem(_clean_input(source), policy)
    if problem:
        raise MarkupTooComplex(problem)


def _nh3_clean(text: str, **options) -> str:
    """``nh3.clean`` with every failure (including a Rust panic, which is not an ``Exception``)
    turned into ``MarkupTooComplex``."""
    try:
        return nh3.clean(text, **options)
    except (KeyboardInterrupt, SystemExit, GeneratorExit):
        raise
    except BaseException as exc:  # noqa: BLE001 - pyo3's PanicException derives BaseException
        raise MarkupTooComplex(
            "This text could not be read. Remove odd markup and try again."
        ) from exc


def _text_of(fragment: str) -> str:
    """Text of a piece of nh3 output. nh3 writes only four entities in text (``&amp; &lt; &gt;
    &nbsp;``), so four plain replacements decode it (much faster than ``html.unescape``)."""
    if "&" not in fragment:
        return fragment
    return (
        fragment.replace("&nbsp;", "\xa0").replace("&lt;", "<").replace("&gt;", ">")
        .replace("&amp;", "&")
    )  # fmt: skip


def _attribute_filter(tag: str, attr: str, value: str) -> str | None:
    """Runs after nh3's own address check (and must never raise: nh3 swallows a filter's
    exception and keeps the attribute). A link with a control character or a line break in it is
    dropped, and so is one that has a placeholder marker in it (a merge field mixed into other
    text; a link that is exactly one placeholder was swapped for a stand-in address before nh3
    saw it); ``colspan`` / ``rowspan`` must be a whole number from 1 to 20."""
    try:
        if attr == "href":
            if _CONTROL_CHARS.search(value) or "\ue000" in value or "\ue001" in value:
                return None
            return value
        if attr in ("colspan", "rowspan"):
            if value.isascii() and value.isdigit() and 1 <= int(value) <= 20:
                return str(int(value))
        return None
    except Exception:  # noqa: BLE001 - whatever it was, the attribute goes
        return None


def _shape(cleaned: str, policy: Policy) -> str:
    """One pass over nh3's well-formed output: tags that are only separators become a space and
    tags nested deeper than ``policy.max_depth`` are dropped (their text stays)."""
    separators = policy.separators - policy.tags
    limit = policy.max_depth
    if not separators and limit is None:
        return cleaned
    # Most texts need no change: look first (cheap), rebuild only when a separator tag is there or
    # the nesting is too deep.
    depth = deepest = 0
    names = set()
    for slash, name in _TAG_NAMES.findall(cleaned):
        names.add(name)
        if name not in VOID_TAGS:
            depth += -1 if slash else 1
            deepest = max(deepest, depth)
    if not (names & separators) and (limit is None or deepest <= limit):
        return cleaned
    out: list[str] = []
    stack: list[bool] = []  # one entry per open kept tag: True = written, False = dropped
    position = 0
    for match in _TAG.finditer(cleaned):
        out.append(cleaned[position : match.start()])
        position = match.end()
        closing, name = match.group(1) == "/", match.group(2)
        if name in separators:
            out.append(" ")
        elif name in VOID_TAGS:
            out.append(match.group(0))
        elif not closing:
            kept = limit is None or len(stack) < limit
            stack.append(kept)
            if kept:
                out.append(match.group(0))
        elif stack and stack.pop():
            out.append(match.group(0))
    out.append(cleaned[position:])
    return "".join(out)


def _clean_once(text: str, policy: Policy, placeholders: bool) -> str:
    """One pass: ``text`` (already through ``_clean_input``) through nh3 and ``_shape``. May raise
    ``MarkupTooComplex``; does not check lengths."""
    nonce = secrets.token_hex(8)
    tokens: list[str] = []

    def stash(match: re.Match) -> str:
        tokens.append(match.group(0))
        return f"\ue000{nonce}_{len(tokens) - 1}\ue001"

    if placeholders:
        text = _PLACEHOLDER_TOKEN.sub(stash, text)
        text = _PLACEHOLDER_HREF.sub(
            lambda m: 'href="{}{}/{}"'.format(
                _STAND_IN, *_MARKER.fullmatch(m.group(1) or m.group(2) or m.group(3)).groups()
            ),
            text,
        )
    allowed = set(policy.tags) | set(policy.separators)
    cleaned = _nh3_clean(
        _BARE_AMPERSAND.sub(_AMP, text),
        tags=allowed,
        clean_content_tags=set(DROP_WITH_CONTENT),
        attributes={tag: set(names) for tag, names in policy.attrs.items()},
        attribute_filter=_attribute_filter,
        url_schemes=set(_URL_SCHEMES),
        url_relative="deny",
        link_rel=None,
        strip_comments=True,
    )
    cleaned = _shape(cleaned.replace(_AMP, "&amp;"), policy)
    if placeholders:

        def put_back(match: re.Match) -> str:
            nonce_in, number = match.group(1), int(match.group(2))
            return tokens[number] if nonce_in == nonce and number < len(tokens) else match.group(0)

        cleaned = _STAND_IN_RE.sub(
            lambda m: (
                f"\ue000{m.group(1)}_{m.group(2)}\ue001"
                if m.group(1) == nonce and int(m.group(2)) < len(tokens)
                else m.group(0)
            ),
            cleaned,
        )
        cleaned = _MARKER.sub(put_back, cleaned)
    # Whatever marker character is still there was typed (as a character reference): not ours.
    return cleaned.replace("\ue000", "").replace("\ue001", "").replace(_AMP, "")


MAX_PASSES = 3


def _clean(text: str, policy: Policy, placeholders: bool) -> str:
    """The sanitised form of ``text``, cleaned until a second pass changes nothing (a browser's
    tree building is not always idempotent: ``<h3>a<h3>b`` nests, then the next pass splits).
    ``MarkupTooComplex`` if it has not settled after ``MAX_PASSES``."""
    current = _clean_once(text, policy, placeholders)
    if "<" not in current:
        # No elements left: plain escaped text is already a fixed point, and re-cleaning a long
        # run of ``&amp;`` would only cost time (a 200k run of ``&`` is 1M characters out).
        return current
    for _ in range(MAX_PASSES - 1):
        following = _clean_once(current, policy, placeholders)
        if following == current:
            return current
        current = following
    if _clean_once(current, policy, placeholders) != current:
        raise MarkupTooComplex("This text has too much formatting; simplify it.")
    return current


def sanitize_html(
    source: str | None,
    *,
    placeholders: bool = False,
    policy: Policy = EMAIL_POLICY,
    strict: bool = False,
) -> str:
    """Return ``source`` reduced to ``policy``.

    ``placeholders=True`` (a template being saved) sets ``{{ name }}`` placeholders aside so they
    survive, and lets a link point at a bare placeholder. Otherwise (rendered output, stored
    bodies) nothing is special: ``{{ ... }}`` is plain text and is escaped like any other text.

    Input over the policy's limits (see ``complexity_problem``) or that cannot be read raises
    ``MarkupTooComplex`` when ``strict`` (writers), otherwise comes back as escaped text (readers:
    never markup, never an error).
    """
    text = _clean_input(source)
    try:
        problem = complexity_problem(text, policy)
        if problem:
            raise MarkupTooComplex(problem)
        cleaned = _clean(text, policy, placeholders)
        # What is stored is read (cleaned) again: a result that would be refused as input is
        # refused now, so a writer never saves a text the readers would show as escaped markup.
        if complexity_problem(cleaned, policy):
            raise MarkupTooComplex(TOO_MUCH_FORMATTING)
        return cleaned
    except MarkupTooComplex:
        if strict:
            raise
        return html.escape(text[: policy.max_input], quote=False)


# Cleaning a long text costs real time and the same stored values are read again and again, by
# every visitor of a careers page. So the texts that this process has already cleaned are
# remembered: the result for an input, and every result for itself (what the save path stored is
# clean by construction, so the first read of it costs nothing). Per process, bounded by entries
# and by characters. Nothing is trusted without having been cleaned once: an input that was never
# seen is always cleaned.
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


def sanitize_job_text(source: str | None, *, strict: bool = False) -> str:
    """A job description, responsibilities or requirements as it may be stored. An empty result
    (no visible text, e.g. ``<p></p>``) is ``""``. Input over the limits comes back as escaped
    text, or raises ``MarkupTooComplex`` when ``strict`` (writers answer with an error)."""
    text = source or ""
    with _clean_lock:
        hit = _clean_cache.get(text)
        if hit is not None:
            _clean_cache.move_to_end(text)
            return hit
    cleaned = sanitize_html(text, policy=JOB_TEXT_POLICY, strict=strict)
    # ``cleaned`` is our own well-formed output (or escaped text), so its tags can be cut out
    # with a regular expression instead of cleaning it a second time.
    visible = _text_of(_TAG.sub("", cleaned))
    cleaned = "" if not _INVISIBLE.sub("", visible) else cleaned.strip()
    _remember_clean(text, cleaned)
    return cleaned


# --- reading the HTML back -------------------------------------------------------------------

# The tags that start or end a block when the text is read back. Everything else is dropped.
_FLOW_TAGS = frozenset({"p", "h3", "h4", "ul", "ol", "li"}) | BLOCK_TAGS


def html_to_text(source: str | None) -> str:
    """The visible text of ``source``: paragraphs and headings are separated by a blank line, list
    items by a line break, ``<br>`` is a line break, scripts and styles contribute nothing, entities
    are decoded. Safe on any input (it never evaluates markup); input over the limits has its
    tag-like parts cut out and is otherwise returned as it is."""
    text = _clean_input(source)
    limits = EMAIL_POLICY
    if complexity_problem(text, limits):
        return _TAGLIKE.sub(" ", text[: limits.max_input])  # tags cut out, nothing evaluated
    try:
        cleaned = _nh3_clean(
            _BARE_AMPERSAND.sub(_AMP, text),
            tags=set(_FLOW_TAGS) | {"br"},
            clean_content_tags=set(DROP_WITH_CONTENT),
            attributes={},
            url_schemes=set(),
            link_rel=None,
            strip_comments=True,
        )
    except MarkupTooComplex:
        return _TAGLIKE.sub(" ", text[: limits.max_input])
    cleaned = cleaned.replace(_AMP, "&amp;")
    blocks: list[tuple[str, str]] = []
    buf: list[str] = []
    li_depth = 0

    def flush() -> None:
        piece = "".join(buf).strip("\n")
        buf.clear()
        if _INVISIBLE.sub("", piece):
            blocks.append(("li" if li_depth else "p", piece))

    position = 0
    for match in _TAG.finditer(cleaned):
        start, end = match.span()
        if start > position:
            buf.append(_text_of(cleaned[position:start]))
        position = end
        slash, name = match.groups()
        closing = bool(slash)
        if name == "br":
            buf.append("\n")
        elif name in _FLOW_TAGS:
            flush()
            if name == "li":
                li_depth = max(0, li_depth + (-1 if closing else 1))
    if position < len(cleaned):
        buf.append(_text_of(cleaned[position:]))
    flush()
    parts: list[str] = []
    previous = ""
    for kind, piece in blocks:
        if parts:
            parts.append("\n" if kind == previous == "li" else "\n\n")
        parts.append(piece)
        previous = kind
    return "".join(parts)


def is_blank_html(source: str | None) -> bool:
    """True when ``source`` shows no text: empty, whitespace, ``<p></p>``, ``<p><br></p>``,
    non-breaking spaces and zero-width characters only."""
    return not _INVISIBLE.sub("", html_to_text(source))


def text_to_html(text: str | None) -> str:
    """Plain text as escaped paragraphs: a blank line starts a paragraph, a single line break
    becomes ``<br>``. Empty text (or text with nothing visible) stays empty. ``html_to_text``
    reads it back, and the result is already in the sanitiser's own form, so cleaning it changes
    nothing."""
    normal = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not _INVISIBLE.sub("", normal):  # nothing visible (e.g. zero-width characters only)
        return ""
    paragraphs = re.split(r"\n[ \t]*\n+", normal)
    built = "".join(
        "<p>" + "<br>".join(html.escape(line, quote=False) for line in para.strip("\n").split("\n"))
        + "</p>"
        for para in paragraphs
        if _INVISIBLE.sub("", para)
    )
    try:  # put it in the sanitiser's own form (for example a non-breaking space becomes &nbsp;)
        return _clean(_clean_input(built), JOB_TEXT_POLICY, False)
    except MarkupTooComplex:
        return built
