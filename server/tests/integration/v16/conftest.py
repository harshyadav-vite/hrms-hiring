"""Fixtures for the v1.6 integration tests (U58).

Everything goes through real HTTP: staff calls use ``api(user)``, candidate calls ``anon_api``.
Shared fixtures from ``core.testing.fixtures`` (company, other_company, make_user, ...) apply. The
job flow helpers are the W2 ones; nothing here changes application code.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def panel_users(make_user, company):
    return [make_user(company=company, roles=["panel_member"]) for _ in range(2)]


@pytest.fixture
def other_recruiter(make_user, other_company):
    return make_user(company=other_company, roles=["recruiter"])


@pytest.fixture
def other_hiring_manager(make_user, other_company):
    return make_user(company=other_company, roles=["hiring_manager"])


@pytest.fixture
def other_department(other_company):
    from apps.masters.models import Department

    return Department.objects.create(company=other_company, name="Audit", code="AUD")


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
    def read() -> str:
        assert captured_otp_codes, "no OTP code was sent"
        return captured_otp_codes[-1]

    return read
