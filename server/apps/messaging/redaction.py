"""What the send log may show of a message (FOLLOWUPS hard gate from U04).

``OutboundMessage.body_html`` is the record of what was sent, so for some emails it holds a live
secret: a staff password-reset link, or a verification code. Anyone who can open the send log or the
(i) list must never be able to read one. Rules, applied everywhere a message is shown (log grid,
detail dialog, (i) list, export) and never to what is stored or delivered:

* types declared ``contains_secret`` in ``rules.TYPE_RULES``: the body is replaced by a
  notice, and long digit runs in the subject are masked (a code in a subject is still a code).
* every other message: the token in a known link pattern (``/status/<token>``,
  ``/reset-password/<token>``, ``?token=``) is masked, so a status or confirm link cannot be used
  from the log.
* Resend never replays a secret-bearing body (see ``services.resend``).
"""

from __future__ import annotations

import re

from apps.messaging.rules import contains_secret

HIDDEN_NOTICE = (
    "<p>This message holds a one-time link or code, so its text is hidden here. "
    "It was sent to the recipient as normal.</p>"
)
MASK = "••••••"

# Only links that are known to carry a token: /status/<token>, /reset-password/<token>, ...
_TOKEN_SEGMENT = re.compile(
    r"(/(?:status|reset-password|confirm|apply|verify|offer|documents)/)"
    r"([A-Za-z0-9_-]{8,})(?=[/?#\"'<>&\s]|$)"
)
_TOKEN_QUERY = re.compile(r"([?&;](?:token|t|key|code|sig|signature|otp)=)[^&\"'<>\s]+", re.I)
_DIGITS = re.compile(r"\b\d{4,10}\b")
_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def body_is_hidden(email_type: str) -> bool:
    return contains_secret(email_type)


def redact_body(email_type: str, html: str) -> str:
    if body_is_hidden(email_type):
        return HIDDEN_NOTICE
    cleaned = _TOKEN_SEGMENT.sub(lambda m: m.group(1) + MASK, html or "")
    return _TOKEN_QUERY.sub(lambda m: m.group(1) + MASK, cleaned)


def redact_subject(email_type: str, subject: str) -> str:
    if body_is_hidden(email_type):
        return _DIGITS.sub(MASK, subject or "")
    return subject or ""


def mask_emails_in_text(text: str) -> str:
    """For error text that may quote an address (``550 <name@x.in> unknown``)."""
    from core.masking import mask_email

    return _EMAIL.sub(lambda m: mask_email(m.group(0)), text or "")
