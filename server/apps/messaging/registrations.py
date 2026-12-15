"""Hooks into core (CONTRACTS 4.16, 4.23). Imported by ``MessagingConfig.ready``.

* the DB template resolver: the company's latest active template for a candidate type, else
  ``None`` so core falls back to the file templates in ``server/templates/email``.
* replay of an already-rendered message (Resend): a resend must send the same words even if the
  template was edited since, and it must go through ``send_email``. While ``replaying`` is active
  the resolver hands back a source that merges the stored subject and body as plain values.
"""

from __future__ import annotations

import contextlib
import contextvars

from core.events import record_event
from core.messaging import (
    RenderedTemplateSource,
    register_post_delivery,
    register_render_guard,
    register_template_resolver,
    registry,
)

_replay: contextvars.ContextVar[tuple | None] = contextvars.ContextVar(
    "hrms_messaging_replay", default=None
)


def _replay_render(context: dict) -> tuple[str, str, str]:
    """The stored message exactly as it went out (Resend): no template, nothing is evaluated."""
    return (
        str(context.get("replay_subject", "")),
        str(context.get("replay_body", "")),
        str(context.get("replay_text", "")),
    )


REPLAY_SOURCE = RenderedTemplateSource(subject="", body_html="", renderer=_replay_render)


@contextlib.contextmanager
def replaying(company_id, email_type: str):
    """Inside the block, ``send_email`` for this company and type renders the replay context."""
    token = _replay.set((str(company_id), email_type))
    try:
        yield
    finally:
        _replay.reset(token)


def _render_company_template(email_type: str, row, context: dict) -> tuple[str, str, str]:
    """Single-pass placeholder substitution: values escaped, nothing evaluated."""
    from apps.messaging import placeholders

    values = placeholders.build_values(email_type, context)
    html = placeholders.render_html(row.body_html, email_type, values)
    return placeholders.render_subject(row.subject, values), html, ""


def resolve_db_template(company_id, email_type: str) -> RenderedTemplateSource | None:
    active = _replay.get()
    if active is not None:
        return REPLAY_SOURCE if active == (str(company_id), email_type) else None
    from apps.messaging.merge_fields import CANDIDATE_TYPES
    from apps.messaging.models import EmailTemplate

    if email_type not in CANDIDATE_TYPES:  # staff emails stay built-in files
        return None
    row = (
        EmailTemplate.objects.filter(company_id=company_id, email_type=email_type, active=True)
        .only("subject", "body_html")
        .first()
    )
    if row is None:
        return None
    return RenderedTemplateSource(
        subject=row.subject,
        body_html=row.body_html,
        renderer=lambda context: _render_company_template(email_type, row, context),
    )


REDACTED_BODY = "<p>The one-time code or link in this message was removed after it was sent.</p>"


def redact_stored_secret(message) -> dict | None:
    """Post-delivery hook: for a type declared ``contains_secret`` (rules.TYPE_RULES) overwrite the
    stored body (and digits in the subject) so the database and its backups hold no live code or
    link. ``body_hash`` stays. A message that failed for good is redacted too."""
    from apps.messaging.redaction import redact_subject
    from apps.messaging.rules import contains_secret

    if not contains_secret(message.email_type) or message.body_html == REDACTED_BODY:
        return None
    record_event(
        event_type="messaging.message.body_redacted",
        company=message.company,
        subject=message,
        source="celery",
        payload={"email_type": message.email_type, "state": message.state},
    )
    return {
        "subject": redact_subject(message.email_type, message.subject),
        "body_html": REDACTED_BODY,
        "body_text": "",
    }


def guard_rendered_email(email_type: str, subject: str, html: str) -> tuple[str, str]:
    """Render guard (defence in depth): whatever a template and its merge values produced, a
    candidate email is cleaned to the allow-list again and refused if it is oversized."""
    from apps.messaging.merge_fields import CANDIDATE_TYPES
    from apps.messaging.sanitizer import sanitize_html
    from apps.messaging.templating import RENDER_MAX_BYTES
    from core.errors import ValidationFailed

    if email_type not in CANDIDATE_TYPES:
        return subject, html
    if len(html.encode()) > RENDER_MAX_BYTES:
        raise ValidationFailed(
            "This email is too long once its details are filled in, so it was not queued.",
            code="EMAIL_TOO_LARGE",
        )
    return subject[:300], sanitize_html(html)


def register_messaging() -> None:
    if resolve_db_template not in registry._template_resolvers:
        register_template_resolver(resolve_db_template)
    register_post_delivery(redact_stored_secret)
    register_render_guard(guard_rendered_email)


register_messaging()


# --- company initialiser: the email templates of a new company (U41) ---------------------------
def _register_company_initialiser() -> None:
    from apps.messaging import company_init
    from core import registries

    registries.company_initialisers.register("email_templates", company_init.initialise, order=30)


_register_company_initialiser()
