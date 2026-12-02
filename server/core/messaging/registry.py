"""Pluggable providers for the messaging pipeline (CONTRACTS section 4.16).

U17 registers DB-backed templates, U05 registers sender credentials and the SMTP/IMAP transport.
Core ships file templates, the ``locmem`` / ``file`` / ``console`` transports and (outside
production) a development sender so the pipeline works before any company is set up.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog
from django.conf import settings


@dataclass
class RenderedTemplateSource:
    subject: str
    body_html: str
    body_text: str = ""
    # When set, the provider renders itself: ``renderer(context) -> (subject, html, text)`` and the
    # three strings above are only informative. U17 uses this so company templates never go
    # through the Django template engine.
    renderer: Callable[[dict], tuple[str, str, str]] | None = None


@dataclass
class SenderCredentials:
    sender_id: uuid.UUID | None
    from_email: str
    from_name: str
    smtp: dict = field(default_factory=dict)
    imap: dict | None = None
    secret: dict = field(default_factory=dict)  # never logged

    def __repr__(self) -> str:  # keep secrets out of logs and tracebacks
        return f"SenderCredentials(from_email={self.from_email!r})"


@dataclass
class DeliveryResult:
    state: str  # sent | failed | channel_off
    provider_message_id: str = ""
    error_code: str = ""
    error: str = ""


@dataclass
class StatusUpdate:
    provider_message_id: str
    state: str
    detail: str = ""


class MessageChannel(Protocol):
    name: str

    def send(self, message: Any) -> DeliveryResult: ...

    def parse_status(self, request: Any) -> list[StatusUpdate]: ...


class WhatsAppProvider(Protocol):
    name: str

    def send(self, message: Any) -> DeliveryResult: ...

    def parse_status(self, request: Any) -> list[StatusUpdate]: ...


class DisabledWhatsAppProvider:
    """Phase 4 will replace this. Until then nothing is ever sent (plan: channel off)."""

    name = "whatsapp"

    def send(self, message: Any) -> DeliveryResult:
        return DeliveryResult(
            state="channel_off", error_code="CHANNEL_OFF", error="WhatsApp is switched off."
        )

    def parse_status(self, request: Any) -> list[StatusUpdate]:
        return []


_template_resolvers: list[Callable] = []
_post_delivery: list[Callable] = []
_render_guards: list[Callable] = []
_sender_resolvers: list[Callable] = []
_transports: dict[str, Callable] = {}
_channels: dict[str, MessageChannel] = {"whatsapp": DisabledWhatsAppProvider()}


def register_template_resolver(fn: Callable[[Any, str], RenderedTemplateSource | None]) -> None:
    """``fn(company_id, email_type) -> RenderedTemplateSource | None`` (None = not mine)."""
    _template_resolvers.insert(0, fn)  # later registrations win


def register_sender_resolver(fn: Callable[[Any, Any], SenderCredentials | None]) -> None:
    """``fn(company_id, sender_id | None) -> SenderCredentials | None``."""
    _sender_resolvers.insert(0, fn)


def register_transport(name: str, factory: Callable[[SenderCredentials], Any]) -> None:
    """``factory(credentials) -> transport`` with ``send(envelope) -> str`` (provider id)."""
    _transports[name] = factory


def register_post_delivery(fn: Callable[[Any], dict | None]) -> None:
    """``fn(message) -> dict | None``, called once a message is final (sent, or failed for good).

    The dict, if any, names ``OutboundMessage`` fields to overwrite (``subject``, ``body_html``,
    ``body_text``). U17 uses it to strip one-time codes and links from stored bodies."""
    if fn not in _post_delivery:
        _post_delivery.append(fn)


def register_render_guard(fn: Callable[[str, str, str], tuple[str, str]]) -> None:
    """``fn(email_type, subject, html) -> (subject, html)`` runs on every rendered email before it
    is stored or sent. It may clean the html or raise ``ValidationFailed`` to refuse it (U17:
    sanitise candidate emails again and cap their size, whatever a template tried to build)."""
    if fn not in _render_guards:
        _render_guards.append(fn)


def apply_render_guards(email_type: str, subject: str, html: str) -> tuple[str, str]:
    for guard in list(_render_guards):
        subject, html = guard(email_type, subject, html)
    return subject, html


def post_delivery_overrides(message) -> dict:
    merged: dict = {}
    for fn in list(_post_delivery):
        try:
            found = fn(message)
        except Exception:  # noqa: BLE001 - a redactor must never undo a delivery
            structlog.get_logger("hrms.messaging").error("messaging.post_delivery_failed")
            continue
        if found:
            merged.update(found)
    return merged


def register_channel(channel: MessageChannel) -> None:
    _channels[channel.name] = channel


def resolve_template(company_id, email_type: str) -> RenderedTemplateSource | None:
    for resolver in _template_resolvers:
        found = resolver(company_id, email_type)
        if found is not None:
            return found
    return None


def dev_sender(company_id) -> SenderCredentials | None:
    """Outside production, with a non-SMTP transport: ``no-reply@<first allowed domain>``."""
    if settings.IS_PROD or settings.MAIL_TRANSPORT == "smtp":
        return None
    from apps.companies.models import Company

    company = Company.objects.filter(pk=company_id).first()
    if company is None or not company.allowed_email_domains:
        return None
    return SenderCredentials(
        sender_id=None,
        from_email=f"no-reply@{company.allowed_email_domains[0]}",
        from_name=company.name,
    )


def resolve_sender(company_id, sender_id) -> SenderCredentials | None:
    for resolver in _sender_resolvers:
        found = resolver(company_id, sender_id)
        if found is not None:
            return found
    return dev_sender(company_id)


def get_transport(name: str, credentials: SenderCredentials):
    factory = _transports.get(name)
    return factory(credentials) if factory else None


def get_channel(name: str) -> MessageChannel | None:
    return _channels.get(name)


def reset_for_tests() -> None:
    """Forget every registered provider except the built-ins (tests only)."""
    _template_resolvers.clear()
    _post_delivery.clear()
    _render_guards.clear()
    _sender_resolvers.clear()
    _transports.clear()
    from core.messaging import transports

    transports.register_builtin()
