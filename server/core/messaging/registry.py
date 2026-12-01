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

from django.conf import settings


@dataclass
class RenderedTemplateSource:
    subject: str
    body_html: str
    body_text: str = ""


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
    _sender_resolvers.clear()
    _transports.clear()
    from core.messaging import transports

    transports.register_builtin()
