"""Checking and rendering email template source (J01).

* ``check_source`` is what runs on save: it limits the template language to a safe few tags,
  sanitises the body, makes sure both texts compile, and lists merge fields the type does not have.
* ``render_preview`` renders a template with sample values the same way delivery does (a bare
  Django engine, plain dict context, autoescape on), then sanitises the result again.

Unknown variables render empty and are reported as warnings (they never block a save).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from django.template import Context, Engine, TemplateSyntaxError
from django.utils.html import strip_tags

from apps.messaging.merge_fields import allowed_keys
from apps.messaging.sanitizer import sanitize_html
from core.errors import ValidationFailed

SUBJECT_MAX = 200
BODY_MAX = 50_000
RENDER_MAX_BYTES = 200 * 1024  # a rendered email larger than this is refused (AS-172)
LITERAL_MAX = 60  # longest quoted text inside a template tag or variable

# The same engine settings as ``core.messaging.rendering``: no loaders, so ``include`` and
# ``extends`` find nothing; only the hrms_format filters.
_engine = Engine(
    dirs=[],
    app_dirs=False,
    autoescape=True,
    libraries={"hrms_format": "core.templatetags.hrms_format"},
    builtins=["core.templatetags.hrms_format"],
)

# Filters a template may use: the hrms_format set plus a few text helpers. Everything else is
# refused, notably safe/safeseq/escape tricks, pprint, ljust/rjust/center, stringformat, make_list,
# truncate*, and anything that can pad or build large output (AS-172).
ALLOWED_FILTERS = frozenset(
    {"date", "date_long", "time12", "datetime", "inr"}
    | {
        "default",
        "default_if_none",
        "upper",
        "lower",
        "title",
        "capfirst",
        "length",
        "yesno",
        "join",
    }
)
ALLOWED_BLOCK_TAGS = frozenset(
    {"if", "elif", "else", "endif", "for", "empty", "endfor", "with", "endwith", "load"}
)
_BLOCK = re.compile(r"\{%\s*(.*?)\s*%\}", re.DOTALL)
_TAG = re.compile(r"\{%\s*(?P<block>.*?)\s*%\}|\{\{\s*(?P<var>.*?)\s*\}\}", re.DOTALL)
_QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
_KEYWORDS = frozenset(
    {"if", "elif", "else", "and", "or", "not", "in", "is", "for", "empty", "as", "with", "reversed",
     "True", "False", "None", "true", "false", "none", "endif", "endfor", "endwith"}
)  # fmt: skip


@dataclass
class Checked:
    subject: str
    body_html: str
    unknown_variables: list[str]


def _variable_roots(expression: str, *, drop_filters: bool) -> list[str]:
    text = _QUOTED.sub(" ", expression)
    if drop_filters:
        text = text.split("|", 1)[0]
    else:  # in a tag, a filter name follows "|": it is not a variable
        text = re.sub(r"\|\s*[A-Za-z_][A-Za-z0-9_]*", " ", text)
    roots = []
    for found in _IDENT.findall(text):
        root = found.split(".", 1)[0]
        if root not in _KEYWORDS:
            roots.append(root)
    return roots


def used_variables(*sources: str) -> list[str]:
    """Names a template reads, in order of first use, without its own loop variables."""
    local: set[str] = {"forloop"}
    names: list[str] = []
    for source in sources:
        for match in _TAG.finditer(source):  # in order of appearance
            if match.group("var") is not None:
                names += _variable_roots(match.group("var"), drop_filters=True)
                continue
            words = match.group("block").split(None, 1)
            if not words:
                continue
            tag, rest = words[0], (words[1] if len(words) > 1 else "")
            if tag == "for":
                head, _, tail = rest.partition(" in ")
                local.update(w.strip() for w in head.replace(",", " ").split() if w.strip())
                names += _variable_roots(tail, drop_filters=False)
            elif tag == "with":
                for assignment in re.split(r"\s+", rest):
                    name, _, value = assignment.partition("=")
                    if value:
                        local.add(name)
                        names += _variable_roots(value, drop_filters=False)
            elif tag in {"if", "elif"}:
                names += _variable_roots(rest, drop_filters=False)
    seen: set[str] = set()
    return [n for n in names if n not in local and not (n in seen or seen.add(n))]


_FILTER_NAME = re.compile(r"\|\s*([A-Za-z_][A-Za-z0-9_]*)")


def _refuse(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(
        "Please correct the highlighted fields.", field_errors={field: [message]}
    )


def _check_filters_and_literals(source: str, field: str) -> None:
    """Only allow-listed filters, and no long quoted text, inside any ``{{ }}`` or ``{% %}``."""
    for match in _TAG.finditer(source):
        inner = match.group("block") or match.group("var") or ""
        for literal in re.findall(r"\"([^\"]*)\"|'([^']*)'", inner):
            if len(literal[0] or literal[1]) > LITERAL_MAX:
                raise _refuse(field, f"Text inside a tag may be at most {LITERAL_MAX} characters.")
        bare = _QUOTED.sub('""', inner)
        for name in _FILTER_NAME.findall(bare):
            if name not in ALLOWED_FILTERS:
                raise _refuse(field, f"The filter '{name}' is not allowed.")


def _check_tags(source: str, field: str) -> None:
    _check_filters_and_literals(source, field)
    for match in _BLOCK.finditer(source):
        words = match.group(1).split()
        tag = words[0] if words else ""
        if tag not in ALLOWED_BLOCK_TAGS:
            raise ValidationFailed(
                "Please correct the highlighted fields.",
                field_errors={
                    field: [f"The tag '{{% {tag} %}}' is not allowed. Use only if, for and with."]
                },
            )
        if tag == "load" and words[1:] != ["hrms_format"]:
            raise ValidationFailed(
                "Please correct the highlighted fields.",
                field_errors={field: ["Only '{% load hrms_format %}' is allowed."]},
            )


def _compile(source: str, field: str) -> None:
    try:
        _engine.from_string(source)
    except TemplateSyntaxError as exc:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={field: [f"The template has a mistake: {str(exc)[:200]}"]},
        ) from None


def check_source(email_type: str, subject: str, body_html: str) -> Checked:
    errors: dict[str, list[str]] = {}
    subject = " ".join(strip_tags(subject or "").split())
    if not subject:
        errors["subject"] = ["This is required."]
    elif len(subject) > SUBJECT_MAX:
        errors["subject"] = [f"Use {SUBJECT_MAX} characters or fewer."]
    body = body_html or ""
    if len(body) > BODY_MAX:
        errors["bodyHtml"] = [f"Use {BODY_MAX:,} characters or fewer."]
    elif not strip_tags(body).strip():
        errors["bodyHtml"] = ["This is required."]
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    _check_tags(subject, "subject")
    _check_tags(body, "bodyHtml")
    clean_body = sanitize_html(body)
    # Nothing may be assembled by the sanitiser: removing markup must not create a tag or a
    # variable (``{<i></i>% debug %}``), and a second pass must change nothing.
    _check_tags(clean_body, "bodyHtml")
    if Counter(_TAG.findall(clean_body)) - Counter(_TAG.findall(body)) or (
        sanitize_html(clean_body) != clean_body
    ):
        raise _refuse(
            "bodyHtml", "Merge fields and tags must not be split by formatting. Rewrite that part."
        )
    if not strip_tags(clean_body).strip():
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"bodyHtml": ["The text is empty once unsafe parts are removed."]},
        )
    _compile(subject, "subject")
    _compile(clean_body, "bodyHtml")
    allowed = allowed_keys(email_type)
    unknown = [n for n in used_variables(subject, clean_body) if n not in allowed]
    return Checked(subject=subject, body_html=clean_body, unknown_variables=unknown)


def render_preview(subject: str, body_html: str, context: dict) -> tuple[str, str]:
    """(subject, sanitised html) for a template source and a plain context. Refuses output over
    the size cap, exactly as delivery does."""
    rendered_subject = _engine.from_string(subject).render(Context(context, autoescape=False))
    rendered_subject = " ".join(rendered_subject.split())  # one line, as at delivery
    html = _engine.from_string(body_html).render(Context(context, autoescape=True))
    if len(html.encode()) > RENDER_MAX_BYTES:
        raise _refuse("bodyHtml", "The message is too long once its merge fields are filled in.")
    return rendered_subject, sanitize_html(html)
