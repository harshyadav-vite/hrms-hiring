"""Rendering of email subject and body (CONTRACTS section 4.16).

The context is a plain dict of strings (never model instances). Templates are rendered with a
bare Django engine: no template loaders (``include``/``extends`` find nothing), HTML autoescape on,
and only the ``hrms_format`` filters available. Rendering happens when the message is queued, so
the send log shows exactly what was sent.
"""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.template import Context, Engine

from core.errors import ValidationFailed
from core.html_sanitizer import html_to_text
from core.messaging import registry

_engine = Engine(
    dirs=[],
    app_dirs=False,
    autoescape=True,
    libraries={"hrms_format": "core.templatetags.hrms_format"},
    builtins=["core.templatetags.hrms_format"],
)

FILE_DIR = Path(settings.BASE_DIR) / "templates" / "email"


def file_template(email_type: str) -> registry.RenderedTemplateSource | None:
    subject_path = FILE_DIR / f"{email_type}.subject.txt"
    html_path = FILE_DIR / f"{email_type}.html"
    if not (subject_path.is_file() and html_path.is_file()):
        return None
    return registry.RenderedTemplateSource(
        subject=subject_path.read_text(encoding="utf-8").strip(),
        body_html=html_path.read_text(encoding="utf-8"),
    )


def render_email(company_id, email_type: str, context: dict) -> tuple[str, str, str]:
    """Returns (subject, html, text). Resolver order: registered (U17 DB templates), then files."""
    source = registry.resolve_template(company_id, email_type) or file_template(email_type)
    if source is None:
        raise ValidationFailed(
            f"There is no template for '{email_type}'.", code="EMAIL_TEMPLATE_MISSING"
        )
    if source.renderer is not None:  # the provider renders itself (no template engine)
        subject, html, text = source.renderer(context)
    else:
        subject = _engine.from_string(source.subject).render(Context(context, autoescape=False))
        html = _engine.from_string(source.body_html).render(Context(context, autoescape=True))
        text = source.body_text and _engine.from_string(source.body_text).render(
            Context(context, autoescape=False)
        )
    subject = " ".join(subject.split())  # a subject is one line, whatever the context held
    subject, html = registry.apply_render_guards(email_type, subject, html)  # may refuse
    return subject, html, text or html_to_text(html).strip()
