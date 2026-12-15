"""Fixtures for the W1 integration sweep (U18).

Everything here goes through real HTTP (``api(user)`` / ``anon_api``); nothing force-authenticates.
The SMTP and IMAP "Test" buttons make network calls in production code, so they are stubbed here
(the stub transport). Mail itself goes to the locmem outbox (``MAIL_TRANSPORT=locmem`` in tests).
"""

from __future__ import annotations

import hashlib

import pytest

from core.testing.fixtures import TEST_PASSWORD


@pytest.fixture(autouse=True)
def stub_mail_server_tests(monkeypatch):
    """The SMTP / IMAP Test buttons would reach the network. Stub them: a passing stub transport."""
    from apps.companies.integrations import imap, smtp

    monkeypatch.setattr(smtp, "test_smtp", lambda **kwargs: (True, "stub transport accepted"))
    monkeypatch.setattr(imap, "test_imap", lambda **kwargs: (True, "stub mailbox selected"))


@pytest.fixture
def password() -> str:
    return TEST_PASSWORD


@pytest.fixture
def co_a(company):
    """Company A (VDTC): the company whose objects the sweep creates."""
    return company


@pytest.fixture
def co_b(other_company):
    """Company B (VITE): the company every foreign user belongs to."""
    return other_company


@pytest.fixture
def co_a_objects(co_a, department):
    """One real row of every kind a W1 detail endpoint can name, all in company A."""
    from apps.companies.models import SenderAddress
    from apps.masters.models import (
        AnswerList,
        EmploymentType,
        Location,
        Qualification,
        ReasonOption,
        RejectionReason,
        Signatory,
        Skill,
    )
    from core.models import Document, DocumentBlob

    location = Location.objects.create(company=co_a, name="Head office", code="HO")
    employment = EmploymentType.objects.create(company=co_a, name="Full-time")
    reason = RejectionReason.objects.create(company=co_a, label="Not a fit")
    skill = Skill.objects.create(company=co_a, name="MS Excel")
    qualification = Qualification.objects.create(company=co_a, name="B.Com")
    answer_list = AnswerList.objects.create(company=co_a, name="Notice period")
    reason_option = ReasonOption.objects.create(
        company=co_a, category="offer_decline", label="Found another job"
    )
    signatory = Signatory.objects.create(company=co_a, name="Anita Rao", title="Director, HR")
    sender = SenderAddress.objects.create(
        company=co_a,
        from_name="VDTC Careers",
        from_email="careers@vdtc.co.in",
        last_test_ok=None,
    )
    data = b"%PNG\r\n\x1a\n-u18-company-a-logo"
    sha = hashlib.sha256(data).hexdigest()
    DocumentBlob.objects.create(sha256=sha, data=data, size_bytes=len(data))
    logo = Document.objects.create(
        company=co_a,
        owner_type="company.logo",
        owner_id=co_a.pk,
        kind="logo",
        original_filename="logo.png",
        content_type="image/png",
        size_bytes=len(data),
        sha256_id=sha,
    )
    return {
        "departments": str(department.pk),
        "locations": str(location.pk),
        "employment-types": str(employment.pk),
        "rejection-reasons": str(reason.pk),
        "skills": str(skill.pk),
        "qualifications": str(qualification.pk),
        "answer-lists": str(answer_list.pk),
        "reasons": str(reason_option.pk),
        "signatories": str(signatory.pk),
        "senders": str(sender.pk),
        "documents": str(logo.pk),
    }


@pytest.fixture(autouse=True)
def queued_work_runs_inline(monkeypatch):
    """Work queued "on commit" (the forgot-password mail, notifications) never fires inside a test's
    single transaction. Run it straight away on the eager worker so the test sees its result."""
    import core.jobs

    monkeypatch.setattr(core.jobs, "enqueue_on_commit", lambda task, **kwargs: task.delay(**kwargs))


@pytest.fixture(autouse=True)
def restore_uuid7_clock():
    """Tests in this package travel in time (idle and absolute session limits, reset expiry).
    ``core.ids`` keeps the last millisecond it minted, so a trip into the future would make ids
    minted later in the same process carry future timestamps. Put the clock state back afterwards
    (the same guard as apps/accounts/tests/conftest.py)."""
    from core import ids

    saved = (ids._last_ms, ids._counter)
    yield
    ids._last_ms, ids._counter = saved
