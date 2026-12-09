"""Fixtures for the W3 integration tests (U28).

Everything goes through real HTTP (``anon_api`` for candidates, ``api(user)`` for staff). Two values
are read from spies because the stored mail row is redacted once delivered (U17, AS-140 / AS-171):
the one-time OTP code and the status link of a confirmation or resend. Nothing here changes
application code.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def captured_otp_codes(monkeypatch):
    """Every OTP code handed to ``send_email`` (newest last)."""
    from apps.candidates.services import otp

    codes: list[str] = []
    real = otp.send_email

    def spy(**kwargs):
        codes.append(kwargs["context"]["code"])
        return real(**kwargs)

    monkeypatch.setattr(otp, "send_email", spy)
    return codes


@pytest.fixture
def sent_code(captured_otp_codes):
    """``sent_code()`` -> the 6-digit code of the newest OTP mail."""

    def read() -> str:
        assert captured_otp_codes, "no OTP code was sent"
        return captured_otp_codes[-1]

    return read


@pytest.fixture(autouse=True)
def captured_application_mails(monkeypatch):
    """Every ``application_received`` mail handed to ``send_email`` (kwargs, newest last)."""
    from apps.candidates.services import apply as apply_service

    mails: list[dict] = []
    real = apply_service.send_email

    def spy(**kwargs):
        mails.append(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(apply_service, "send_email", spy)
    return mails
