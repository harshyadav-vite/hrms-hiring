"""Which messages can be resent, and how (one place for the selector and the service)."""

from __future__ import annotations

from apps.messaging.merge_fields import CANDIDATE_TYPES
from core.models import OutboundMessage

# Resent by regenerating through the service that owns the secret, never by replaying the body.
REGENERATED_TYPES = frozenset({"staff_password_reset"})
# A verification code is useless later and has no owner to regenerate it: the candidate asks again.
NEVER_RESENT = frozenset({"otp_code"})
REPLAYED_TYPES = frozenset(CANDIDATE_TYPES) - NEVER_RESENT


def resend_block_reason(message: OutboundMessage) -> str | None:
    """Plain-English reason this message cannot be resent now, or None when it can."""
    if message.channel != "email":
        return "Only emails can be resent."
    if message.state in (OutboundMessage.STATE_QUEUED, OutboundMessage.STATE_SENDING):
        return "This message is still being sent. Wait for it to finish."
    if message.email_type in NEVER_RESENT:
        return "A verification code cannot be resent. The candidate can ask for a new one."
    if message.email_type not in REPLAYED_TYPES | REGENERATED_TYPES:
        return "This kind of email cannot be resent from here."
    return None
