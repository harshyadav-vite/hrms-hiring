"""IMAP connection, Test and Sent-folder copy. Same rules as ``smtp.py``: no credential in any
message, every connection through ``hostguard``."""

from __future__ import annotations

import imaplib
import re
import socket
import ssl
import time

import structlog

from apps.companies.integrations import hostguard

log = structlog.get_logger("hrms.mail")

FOLDER_RE = re.compile(r"^[A-Za-z0-9 ._/\[\]-]{1,100}$")  # no quotes, no control characters


class _GuardedIMAP(imaplib.IMAP4):
    def _create_socket(self, timeout):
        return hostguard.connect(self.host, self.port, timeout or hostguard.CONNECT_TIMEOUT)


class _GuardedIMAPSSL(imaplib.IMAP4_SSL):
    def _create_socket(self, timeout):
        sock = hostguard.connect(self.host, self.port, timeout or hostguard.CONNECT_TIMEOUT)
        return self.ssl_context.wrap_socket(sock, server_hostname=self.host)


def describe_error(exc: BaseException) -> str:
    if isinstance(exc, hostguard.MailHostRefused):
        return str(exc)
    if isinstance(exc, imaplib.IMAP4.error):
        return (
            "The server refused the request (login or folder). "
            "Check the username, password and Sent folder name."
        )
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "The server's security certificate could not be verified."
    if isinstance(exc, ssl.SSLError):
        return "The secure connection could not be set up. Check the port and security setting."
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "The server did not answer in time."
    if isinstance(exc, (ConnectionError, OSError)):
        return "Could not connect to the mail server. Check the host name and port."
    return f"The mail server could not be used ({type(exc).__name__})."


def quote_folder(folder: str) -> str:
    if not FOLDER_RE.match(folder or ""):
        raise ValueError("invalid folder name")
    return f'"{folder}"'


def open_imap(
    *,
    host: str,
    port: int,
    security: str,
    username: str,
    password: str,
    timeout: float = hostguard.CONNECT_TIMEOUT,
) -> imaplib.IMAP4:
    """Connect, secure and log in. The caller must ``logout()`` it."""
    hostguard.check_port(port, "imap")
    context = ssl.create_default_context()
    if security == "ssl":
        conn: imaplib.IMAP4 = _GuardedIMAPSSL(host, port, ssl_context=context, timeout=timeout)
    else:
        conn = _GuardedIMAP(host, port, timeout=timeout)
        conn.starttls(ssl_context=context)
    try:
        conn.login(username, password)
    except Exception:
        _logout(conn)
        raise
    return conn


def _logout(conn) -> None:
    try:
        conn.logout()
    except Exception:  # noqa: BLE001
        try:
            conn.shutdown()
        except Exception:  # noqa: BLE001
            pass


def test_imap(*, host, port, security, folder, username, password) -> tuple[bool, str]:
    """Login and SELECT the Sent folder (read-only). Returns ``(ok, detail)``."""
    try:
        mailbox = quote_folder(folder)
        conn = open_imap(
            host=host, port=port, security=security, username=username, password=password
        )
    except ValueError:
        return False, "The Sent folder name has characters that are not allowed."
    except Exception as exc:  # noqa: BLE001
        log.info("companies.imap.test_failed", error=type(exc).__name__)
        return False, describe_error(exc)
    try:
        status, _ = conn.select(mailbox, readonly=True)
        if status != "OK":
            return False, f"Logged in, but the folder {folder} could not be opened."
        return True, f"Logged in and opened the {folder} folder."
    except Exception as exc:  # noqa: BLE001
        return False, describe_error(exc)
    finally:
        _logout(conn)


def append_to_sent(*, host, port, security, folder, username, password, data: bytes) -> None:
    """``APPEND`` the message to the Sent folder with the ``\\Seen`` flag. Raises on failure."""
    mailbox = quote_folder(folder)
    conn = open_imap(host=host, port=port, security=security, username=username, password=password)
    try:
        status, _ = conn.append(mailbox, "(\\Seen)", imaplib.Time2Internaldate(time.time()), data)
        if status != "OK":
            raise imaplib.IMAP4.error("append refused")
    finally:
        _logout(conn)
