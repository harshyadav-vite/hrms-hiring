"""Stand-ins for smtplib / imaplib connections. Tests never use real credentials or networks."""

from __future__ import annotations

import imaplib
import smtplib

SMTP_PASSWORD = "Smtp-Secret-Pw-123"  # test-only value
IMAP_PASSWORD = "Imap-Secret-Pw-456"  # test-only value


class FakeSMTP:
    def __init__(self, calls: list):
        self.calls = calls

    def noop(self):
        self.calls.append(("noop",))
        return 250, b"OK"

    def sendmail(self, from_addr, to_addrs, data):
        self.calls.append(("sendmail", from_addr, list(to_addrs), data))
        return {}

    def quit(self):
        self.calls.append(("quit",))


class FakeIMAP:
    def __init__(self, calls: list, *, select_ok=True, append_ok=True):
        self.calls, self.select_ok, self.append_ok = calls, select_ok, append_ok

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return ("OK" if self.select_ok else "NO"), [b"0"]

    def append(self, mailbox, flags, date_time, message):
        self.calls.append(("append", mailbox, flags, message))
        return ("OK" if self.append_ok else "NO"), [b"done"]

    def logout(self):
        self.calls.append(("logout",))


def install(monkeypatch, *, smtp_error=None, imap_error=None, select_ok=True, append_ok=True):
    """Patch ``open_smtp`` / ``open_imap``; returns the list of calls (with credentials seen)."""
    from apps.companies.integrations import imap, smtp

    calls: list = []

    def open_smtp(**kw):
        calls.append(
            ("open_smtp", kw["host"], kw["port"], kw["security"], kw["username"], kw["password"])
        )
        if smtp_error is not None:
            raise smtp_error
        return FakeSMTP(calls)

    def open_imap(**kw):
        calls.append(
            ("open_imap", kw["host"], kw["port"], kw["security"], kw["username"], kw["password"])
        )
        if imap_error is not None:
            raise imap_error
        return FakeIMAP(calls, select_ok=select_ok, append_ok=append_ok)

    monkeypatch.setattr(smtp, "open_smtp", open_smtp)
    monkeypatch.setattr(imap, "open_imap", open_imap)
    return calls


AUTH_ERROR = smtplib.SMTPAuthenticationError(535, b"5.7.8 bad credentials for user")
IMAP_ERROR = imaplib.IMAP4.error("LOGIN failed")
