"""Built-in transports: ``locmem`` (tests), ``file`` (worktrees, e2e), ``console`` (dev terminal).

A transport has ``send(envelope) -> provider_message_id`` and may have ``append_to_sent(bytes)``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field
from email.utils import formataddr, make_msgid
from pathlib import Path

from django.conf import settings
from django.core import mail
from django.core.mail import EmailMultiAlternatives

from core.messaging.registry import register_transport


class TransportError(Exception):
    """A delivery attempt failed in a way that may succeed later (the task retries)."""


@dataclass
class Envelope:
    from_email: str
    from_name: str
    to: list[str]
    cc: list[str]
    bcc: list[str]
    subject: str
    html: str
    text: str
    reply_to: str
    headers: dict[str, str] = field(default_factory=dict)
    attachments: list[tuple[str, bytes, str]] = field(default_factory=list)  # name, bytes, type
    ics: bytes | None = None
    ics_method: str = "REQUEST"

    def to_mime(self) -> EmailMultiAlternatives:
        message = EmailMultiAlternatives(
            subject=self.subject,
            body=self.text,
            from_email=formataddr((self.from_name, self.from_email)),
            to=self.to,
            cc=self.cc,
            bcc=self.bcc,
            reply_to=[self.reply_to],
            headers={
                "Message-ID": make_msgid(domain=self.from_email.split("@")[-1]),
                **self.headers,
            },
        )
        message.attach_alternative(self.html, "text/html")
        for name, data, content_type in self.attachments:
            message.attach(name, data, content_type)
        if self.ics:
            message.attach("invite.ics", self.ics, f"text/calendar; method={self.ics_method}")
        return message


class LocmemTransport:
    """Appends to ``django.core.mail.outbox`` (set up by the test runner)."""

    def send(self, envelope: Envelope) -> str:
        message = envelope.to_mime()
        message.message()  # build the MIME now so a malformed message fails here, like a real send
        if not hasattr(mail, "outbox"):
            mail.outbox = []
        mail.outbox.append(message)
        return message.extra_headers["Message-ID"]


class FileTransport:
    """Writes one ``.eml`` per message to ``MAIL_FILE_DIR`` (inspect it in any mail client)."""

    def send(self, envelope: Envelope) -> str:
        directory = Path(settings.MAIL_FILE_DIR or ".mail")
        try:
            directory.mkdir(parents=True, exist_ok=True)
            message = envelope.to_mime()
            stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S")
            path = directory / f"{stamp}-{uuid.uuid4().hex[:8]}.eml"
            path.write_bytes(message.message().as_bytes())
        except OSError as exc:
            raise TransportError(f"Could not write the mail file: {type(exc).__name__}") from exc
        return message.extra_headers["Message-ID"]


class ConsoleTransport:
    def send(self, envelope: Envelope) -> str:
        message = envelope.to_mime()
        print(  # noqa: T201 - this transport exists to print
            f"--- mail to {envelope.to} cc {envelope.cc}\n"
            f"Subject: {envelope.subject}\n{envelope.text}"
        )
        return message.extra_headers["Message-ID"]


def register_builtin() -> None:
    register_transport("locmem", lambda credentials: LocmemTransport())
    register_transport("file", lambda credentials: FileTransport())
    register_transport("console", lambda credentials: ConsoleTransport())


register_builtin()
