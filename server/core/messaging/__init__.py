"""Messaging pipeline (CONTRACTS section 4.16). Import the public names from here."""

from core.messaging.ics import IcsEvent, build_ics
from core.messaging.registry import (
    DeliveryResult,
    DisabledWhatsAppProvider,
    MessageChannel,
    RenderedTemplateSource,
    SenderCredentials,
    StatusUpdate,
    WhatsAppProvider,
    register_channel,
    register_post_delivery,
    register_render_guard,
    register_sender_resolver,
    register_template_resolver,
    register_transport,
)
from core.messaging.service import EMAIL_TYPES, Attachment, send_email

__all__ = [
    "EMAIL_TYPES",
    "Attachment",
    "DeliveryResult",
    "DisabledWhatsAppProvider",
    "IcsEvent",
    "MessageChannel",
    "RenderedTemplateSource",
    "SenderCredentials",
    "StatusUpdate",
    "WhatsAppProvider",
    "build_ics",
    "register_channel",
    "register_post_delivery",
    "register_render_guard",
    "register_sender_resolver",
    "register_template_resolver",
    "register_transport",
    "send_email",
]
