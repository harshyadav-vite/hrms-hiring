"""Allow-list HTML sanitiser for email templates (security guide section 8, OWASP A03).

Email bodies are written by staff but read in every mail client and in the staff preview, so the
saved text keeps only a small set of tags and attributes: p, br, strong, em, ul, ol, li, a[href],
and basic tables. Scripts, styles, event handlers, ``javascript:`` links, forms, frames and
comments are removed. When a template is saved, ``{{ name }}`` placeholders are set aside before
the HTML is parsed and put back afterwards, so merge fields survive; a link may only point at a
bare placeholder (``href="{{ status_link }}"``) or at a ``http``, ``https`` or ``mailto`` address.

``sanitize_html`` is also used on the *rendered* body for previews and the message detail, so a
value merged into a template (a candidate's name, a typed meeting link) can never add markup.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

ALLOWED_TAGS = frozenset(
    {"p", "br", "strong", "em", "ul", "ol", "li", "a", "table", "thead", "tbody", "tr", "th", "td"}
)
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
ALLOWED_ATTRS: dict[str, frozenset[str]] = {
    "a": frozenset({"href"}),
    "th": frozenset({"colspan", "rowspan"}),
    "td": frozenset({"colspan", "rowspan"}),
}
SAFE_SCHEMES = ("http://", "https://", "mailto:")

_PLACEHOLDER_TOKEN = re.compile(r"\{\{\s*[a-z_]+\s*\}\}")  # the only template syntax there is
_PLACEHOLDER = re.compile("(\\d+)")
_PURE_VARIABLE = re.compile(r"^\{\{\s*[a-z_]+\s*\}\}$")
_CONTROL = re.compile(r"[\x00-\x20\x7f-\x9f​-‏  ﻿]")
_ENTITY = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,31}$")
_CHARREF = re.compile(r"^(?:[0-9]{1,7}|[xX][0-9a-fA-F]{1,6})$")


def _safe_href(value: str, tokens: list[str]) -> str | None:
    """The link as it may be kept, or None to drop it."""
    restored = _PLACEHOLDER.sub(lambda m: tokens[int(m.group(1))], value).strip()
    if tokens and _PURE_VARIABLE.match(restored):  # only a placeholder set aside on save
        return restored
    if "" in value:  # a merge field mixed with other text could build any scheme
        return None
    compact = _CONTROL.sub("", value).lower()
    if compact.startswith(SAFE_SCHEMES) and not any(ch in value for ch in "\x00\r\n"):
        return value.strip()
    return None


class _Sanitizer(HTMLParser):
    def __init__(self, tokens: list[str]) -> None:
        super().__init__(convert_charrefs=False)
        self.tokens = tokens
        self.out: list[str] = []
        self.open: list[str] = []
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
        if tag not in ALLOWED_TAGS:
            return  # unknown tag: dropped, its text stays
        parts = [tag]
        for name, value in attrs:
            name = name.lower()
            if name not in ALLOWED_ATTRS.get(tag, frozenset()) or value is None:
                continue
            if name == "href":
                safe = _safe_href(value, self.tokens)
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
        if tag in ALLOWED_TAGS and tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.skipping:
            if tag == self.skipping:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.skipping = None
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


def sanitize_html(source: str, *, placeholders: bool = False) -> str:
    """Return ``source`` reduced to the allow-list.

    ``placeholders=True`` (a template being saved) sets ``{{ name }}`` placeholders aside so they
    survive, and lets a link point at a bare placeholder. Otherwise (rendered output, stored
    bodies) nothing is special: ``{{ ... }}`` is plain text and is escaped like any other text.
    """
    text = (source or "").replace("", "").replace("", "")
    tokens: list[str] = []

    def stash(match: re.Match) -> str:
        tokens.append(match.group(0))
        return f"{len(tokens) - 1}"

    parser = _Sanitizer(tokens)
    parser.feed(_PLACEHOLDER_TOKEN.sub(stash, text) if placeholders else text)
    parser.close()
    cleaned = parser.finish()
    return _PLACEHOLDER.sub(lambda m: tokens[int(m.group(1))], cleaned)
