"""Per-email-type rules for the send log: what is secret, and how a resend works.

Every type in ``EMAIL_TYPES`` is declared here (a test fails for an undeclared one), so a new type
has to decide. ``contains_secret=True`` means the stored ``body_html`` holds a live link or code:

* the body is hidden in the log list, detail, (i) list and export (``redaction``);
* Resend never replays it: ``resend="regenerate"`` asks the owning service for a fresh secret
  (password reset), ``resend="refuse"`` says why it cannot be done (verification code: the
  candidate asks for a new one), ``resend="replay"`` sends the stored words again (everything else).
"""

from __future__ import annotations

from dataclasses import dataclass

from core.models import OutboundMessage

REPLAY, REGENERATE, REFUSE = "replay", "regenerate", "refuse"


@dataclass(frozen=True)
class TypeRule:
    contains_secret: bool = False
    resend: str = REPLAY
    refuse_reason: str = "This kind of email cannot be resent from here."


TYPE_RULES: dict[str, TypeRule] = {
    "otp_code": TypeRule(
        contains_secret=True,
        resend=REFUSE,
        refuse_reason="A verification code cannot be resent. The candidate can ask for a new one.",
    ),
    "application_received": TypeRule(),
    "interview_invitation": TypeRule(),
    "interview_changed": TypeRule(),
    "interview_reminder": TypeRule(),
    "documents_requested": TypeRule(),
    "documents_reupload": TypeRule(),
    "documents_reminder": TypeRule(),
    "offer_letter": TypeRule(),
    "rejection": TypeRule(),
    "staff_password_reset": TypeRule(contains_secret=True, resend=REGENERATE),
    "staff_new_device": TypeRule(resend=REFUSE),
    "staff_notification": TypeRule(resend=REFUSE),
}


def rule_for(email_type: str) -> TypeRule:
    """An undeclared type is treated as secret and not resendable (the safe side)."""
    return TYPE_RULES.get(email_type, TypeRule(contains_secret=True, resend=REFUSE))


def secret_types() -> list[str]:
    return [t for t, r in TYPE_RULES.items() if r.contains_secret]


def contains_secret(email_type: str) -> bool:
    return rule_for(email_type).contains_secret


def resend_block_reason(message: OutboundMessage) -> str | None:
    """Plain-English reason this message cannot be resent now, or None when it can."""
    if message.channel != "email":
        return "Only emails can be resent."
    if message.state in (OutboundMessage.STATE_QUEUED, OutboundMessage.STATE_SENDING):
        return "This message is still being sent. Wait for it to finish."
    rule = rule_for(message.email_type)
    if rule.resend == REFUSE:
        return rule.refuse_reason
    return None
