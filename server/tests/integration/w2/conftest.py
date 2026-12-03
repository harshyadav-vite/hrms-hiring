"""Fixtures for the W2 integration sweeps (U24).

Everything goes through real HTTP (``api(user)`` / ``anon_api``). The OTP code is read from a spy on
the send call because the stored mail body is redacted once delivered (AS-140 / AS-171).
"""

from __future__ import annotations

import pytest

from tests.integration.w2.helpers import pdf_bytes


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


@pytest.fixture
def panel_users(make_user, company):
    return [make_user(company=company, roles=["panel_member"]) for _ in range(2)]


@pytest.fixture
def attach_logo(company):
    """Give company A a logo so the public logo endpoint has something to serve."""
    import hashlib

    from core.models import Document, DocumentBlob

    data = b"\x89PNG\r\n\x1a\n-u24-logo"
    digest = hashlib.sha256(data).hexdigest()
    DocumentBlob.objects.get_or_create(
        sha256=digest, defaults={"data": data, "size_bytes": len(data)}
    )
    logo = Document.objects.create(
        company=company,
        owner_type="company.logo",
        owner_id=company.pk,
        kind="logo",
        original_filename="logo.png",
        content_type="image/png",
        size_bytes=len(data),
        sha256_id=digest,
    )
    company.logo = logo
    company.save(update_fields=["logo"])
    return logo


@pytest.fixture
def pdf_document(company):
    """A stored PDF (for test-set papers) of company A."""
    from apps.assessments.factories import make_document

    return make_document(company, owner_type="assessments.file", name="paper.pdf", data=pdf_bytes())
