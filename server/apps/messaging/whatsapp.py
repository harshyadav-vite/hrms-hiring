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
TIMESTAMP_HEADERS = ("X-Webhook-Timestamp", "X-Hub-Timestamp", "X-Timestamp")
TIMESTAMP_TOLERANCE_SECONDS = 300  # a request older (or newer) than this is refused
REPLAY_WINDOW_SECONDS = 3600  # accepted signatures are remembered at least this long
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


def signed_payload(timestamp: str, body: bytes) -> bytes:
    """What the provider signs: ``<unix seconds>.<raw body>`` (the timestamp cannot be swapped)."""
    return timestamp.encode() + b"." + body


def expected_signature(secret: str, body: bytes, timestamp: str) -> str:
    return hmac.new(secret.encode(), signed_payload(timestamp, body), hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, header_value: str | None, timestamp: str) -> bool:
    """HMAC-SHA256 over ``<timestamp>.<body>``, as ``sha256=<hex>`` or bare hex, constant time."""
    if not secret or not header_value or not timestamp:
        return False
    supplied = header_value.strip()
    if supplied.lower().startswith("sha256="):
        supplied = supplied[7:]
    expected = expected_signature(secret, body, timestamp)
    return hmac.compare_digest(supplied.lower().encode(), expected.encode())


def timestamp_from(headers) -> str | None:
    for name in TIMESTAMP_HEADERS:
        value = headers.get(name)
        if value:
            return value.strip()
    return None


def timestamp_is_fresh(value: str | None, *, now: float) -> bool:
    """Unix seconds within the tolerance of ``now`` (either side)."""
    if not value or not value.isdigit() or len(value) > 12:
        return False
    return abs(now - int(value)) <= TIMESTAMP_TOLERANCE_SECONDS


def signature_from(headers) -> str | None:
    for name in SIGNATURE_HEADERS:
        value = headers.get(name)
        if value:
            return value
    return None


def get_provider(config=None) -> DisabledWhatsAppProvider:
    """The adapter for a company's config. No provider is connected in this release."""
    return DisabledWhatsAppProvider()
