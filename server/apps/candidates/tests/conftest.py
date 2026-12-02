"""Fixtures of the candidate-access tests: a published job, the OTP code read back from the mail row,
and a clock that can be moved by minutes (rate limits, 60-second resend, 10-minute expiry)."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from apps.forms.factories import ensure_form_version
from apps.jobs.factories import JobPostFactory
from core import ids

IST = ZoneInfo("Asia/Kolkata")
SEND_URL = "/api/v1/public/otp/send"
VERIFY_URL = "/api/v1/public/otp/verify"


@pytest.fixture(autouse=True)
def restore_uuid7_clock():
    saved = (ids._last_ms, ids._counter)
    yield
    ids._last_ms, ids._counter = saved


@pytest.fixture(autouse=True)
def fresh_cors_cache():
    """The union of allowed origins is cached for 30 s in the process-wide cache; a test must not
    see the companies of the test before it."""
    from core.middleware import clear_public_origins_cache

    clear_public_origins_cache()
    yield
    clear_public_origins_cache()


@pytest.fixture
def job(company):
    """A published, public job of ``company`` with a form version."""
    post = JobPostFactory(
        company=company, state="published", slug="audit-associate", title="Audit Associate"
    )
    ensure_form_version(post)
    return post


@pytest.fixture(autouse=True)
def captured_codes(monkeypatch):
    """Every code handed to ``send_email`` (newest last). The stored email body is redacted once
    delivered (U17), so tests never read a code from it."""
    from apps.candidates.services import otp

    codes: list[str] = []
    real = otp.send_email

    def spy(**kwargs):
        codes.append(kwargs["context"]["code"])
        return real(**kwargs)

    monkeypatch.setattr(otp, "send_email", spy)
    return codes


@pytest.fixture
def sent_code(captured_codes):
    """``sent_code()`` -> the 6-digit code of the newest ``otp_code`` email."""

    def read() -> str:
        assert captured_codes, "no code was sent"
        return captured_codes[-1]

    return read


@pytest.fixture
def clock():
    """Freezes time at a fixed past moment (10:00 IST, 30-11-2026, far from an hour
    boundary in UTC); ``clock.shift(seconds=61)`` moves it on. Stops at the end of the test."""
    import time_machine

    traveller = time_machine.travel(dt.datetime(2026, 11, 30, 10, 0, tzinfo=IST), tick=False)
    coordinates = traveller.start()

    class Clock:
        def shift(self, **kwargs):
            coordinates.shift(dt.timedelta(**kwargs))

    try:
        yield Clock()
    finally:
        traveller.stop()


def send_body(job, email="ravi.kumar@example.test", **extra):
    return {"purpose": "apply", "email": email, "jobId": str(job.id), **extra}
