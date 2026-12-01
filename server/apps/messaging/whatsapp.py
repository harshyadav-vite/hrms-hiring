"""The provider-neutral WhatsApp structure (built, switched off).

``BaseWhatsAppProvider`` is what any provider adapter must implement (send, read delivery status
from a webhook, check a webhook signature). The only adapter shipped is core's
``DisabledWhatsAppProvider``, which sends nothing and answers "channel off". ``get_provider`` always
returns it: connecting a real provider later is one adapter class registered here and a settings
change, with no change to the hiring flow.
"""

from __future__ import annotations

import hashlib
import hmac
from abc import ABC, abstractmethod
from typing import Any

from core.messaging import DeliveryResult, DisabledWhatsAppProvider, StatusUpdate

SIGNATURE_HEADERS = ("X-Hub-Signature-256", "X-Signature-256", "X-Webhook-Signature")
NO_PROVIDER = "No provider connected"


class BaseWhatsAppProvider(ABC):
    """What a provider adapter provides. Nothing here is called while the channel is off."""

    name: str = "whatsapp"

    @abstractmethod
    def send(self, message: Any) -> DeliveryResult: ...

    @abstractmethod
    def parse_status(self, request: Any) -> list[StatusUpdate]: ...

    def verify_signature(self, secret: str, body: bytes, header_value: str | None) -> bool:
        return verify_signature(secret, body, header_value)


def expected_signature(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, header_value: str | None) -> bool:
    """HMAC-SHA256 of the raw body, as ``sha256=<hex>`` or bare hex, compared in constant time."""
    if not secret or not header_value:
        return False
    supplied = header_value.strip()
    if supplied.lower().startswith("sha256="):
        supplied = supplied[7:]
    return hmac.compare_digest(supplied.lower().encode(), expected_signature(secret, body).encode())


def signature_from(headers) -> str | None:
    for name in SIGNATURE_HEADERS:
        value = headers.get(name)
        if value:
            return value
    return None


def get_provider(config=None) -> DisabledWhatsAppProvider:
    """The adapter for a company's config. No provider is connected in this release."""
    return DisabledWhatsAppProvider()
