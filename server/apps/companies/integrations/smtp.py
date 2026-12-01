"""SMTP connection, Test and the ``smtp`` mail transport (J07, backend guide "Email").

Secrets are passed in as arguments, never stored on objects that get logged, and never part of an
error text: ``describe_error`` builds messages from the exception *class* and SMTP reply *code*
only.
"""

from __future__ import annotations

import smtplib
import socket
import ssl

import structlog

from apps.companies.integrations import hostguard, imap
from core.messaging.transports import Envelope, TransportError

log = structlog.get_logger("hrms.mail")


class _GuardedSMTP(smtplib.SMTP):
    def _get_socket(self, host, port, timeout):
        return hostguard.connect(host, port, timeout)


class _GuardedSMTPSSL(smtplib.SMTP_SSL):
    def _get_socket(self, host, port, timeout):
        sock = hostguard.connect(host, port, timeout)
        return self.context.wrap_socket(sock, server_hostname=self._host)


def describe_error(exc: BaseException) -> str:
    """A short, credential-free explanation an administrator can act on."""
    if isinstance(exc, hostguard.MailHostRefused):
        return str(exc)
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return f"The server refused the login ({exc.smtp_code}). Check the username and password."
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return "The server does not support a required feature (secure connection or login)."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return f"The server refused the sender address ({exc.smtp_code})."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The server refused every recipient address."
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"The server answered with an error ({exc.smtp_code})."
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "The server's security certificate could not be verified."
    if isinstance(exc, ssl.SSLError):
        return "The secure connection could not be set up. Check the port and security setting."
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "The server did not answer in time."
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return "The server closed the connection."
    if isinstance(exc, (ConnectionError, OSError)):
        return "Could not connect to the mail server. Check the host name and port."
    return f"The mail server could not be used ({type(exc).__name__})."


def open_smtp(
    *,
    host: str,
    port: int,
    security: str,
    username: str,
    password: str,
    timeout: float = hostguard.CONNECT_TIMEOUT,
) -> smtplib.SMTP:
    """Connect, secure and log in. The caller must ``quit()`` it. Raises on any failure."""
    hostguard.check_port(port, "smtp")
    context = ssl.create_default_context()
    if security == "ssl":
        conn: smtplib.SMTP = _GuardedSMTPSSL(host, port, timeout=timeout, context=context)
        conn.ehlo()
    else:
        conn = _GuardedSMTP(host, port, timeout=timeout)
        conn.ehlo()
        conn.starttls(context=context)
        conn.ehlo()
    try:
        if username:
            conn.login(username, password)
    except Exception:
        _close(conn)
        raise
    return conn


def _close(conn) -> None:
    try:
        conn.quit()
    except Exception:  # noqa: BLE001 - the connection may already be gone
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def test_smtp(*, host, port, security, username, password) -> tuple[bool, str]:
    """Connect, log in and NOOP. Returns ``(ok, detail)``; detail never holds a credential."""
    try:
        conn = open_smtp(
            host=host, port=port, security=security, username=username, password=password
        )
    except Exception as exc:  # noqa: BLE001 - every failure becomes a readable detail
        log.info("companies.smtp.test_failed", error=type(exc).__name__)
        return False, describe_error(exc)
    try:
        code, _ = conn.noop()
        ok = 200 <= code < 300
        return ok, "Connected, logged in and the server answered." if ok else (
            f"The server answered NOOP with {code}."
        )
    except Exception as exc:  # noqa: BLE001
        return False, describe_error(exc)
    finally:
        _close(conn)


class SmtpTransport:
    """``register_transport("smtp", ...)``: sends through the company's SMTP server; the caller then
    asks ``append_to_sent`` for the IMAP Sent copy (a failure there is only a warning)."""

    def __init__(self, credentials) -> None:
        self._smtp = credentials.smtp
        self._imap = credentials.imap
        self._secret = credentials.secret
        self._sent_bytes: bytes | None = None

    def send(self, envelope: Envelope) -> str:
        if not self._smtp.get("host"):
            raise TransportError("The mail server is not set up for this company.")
        message = envelope.to_mime()
        mime = message.message()
        data = mime.as_bytes()
        try:
            conn = open_smtp(
                host=self._smtp["host"],
                port=self._smtp["port"],
                security=self._smtp["security"],
                username=self._secret.get("smtp_username", ""),
                password=self._secret.get("smtp_password", ""),
            )
        except hostguard.MailHostRefused as exc:
            raise TransportError(str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            raise TransportError(describe_error(exc)) from None
        try:
            conn.sendmail(envelope.from_email, message.recipients(), data)
        except Exception as exc:  # noqa: BLE001
            raise TransportError(describe_error(exc)) from None
        finally:
            _close(conn)
        self._sent_bytes = data  # the exact bytes that went out, with their own Message-ID
        return str(mime["Message-ID"])

    def append_to_sent(self, _ignored: bytes | None = None) -> None:
        """Copy the message just sent to the Sent folder (flag ``\\Seen``). Raises on failure."""
        if self._sent_bytes is None or not self._imap:
            return
        imap.append_to_sent(
            host=self._imap["host"],
            port=self._imap["port"],
            security=self._imap["security"],
            folder=self._imap.get("sent_folder", "Sent"),
            username=self._secret.get("imap_username", ""),
            password=self._secret.get("imap_password", ""),
            data=self._sent_bytes,
        )


def transport_factory(credentials) -> SmtpTransport:
    return SmtpTransport(credentials)
