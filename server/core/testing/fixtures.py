"""Shared pytest fixtures (CONTRACTS section 4.25). Registered by the root ``conftest.py``."""

from __future__ import annotations

import datetime as dt
import itertools
from zoneinfo import ZoneInfo

import pytest

from core.testing.clients import anonymous_client, client_for

IST = ZoneInfo("Asia/Kolkata")
TEST_PASSWORD = "Test-Password-123!"


@pytest.fixture
def company(db):
    """A VDTC-like company: code VDTC, allowed sender domain vdtc.co.in, setup complete."""
    from apps.companies.models import Company

    return Company.objects.create(
        name="V. D. Tiwari & Co.",
        legal_name="V. D. Tiwari & Co., Chartered Accountants",
        slug="vdtc",
        code="VDTC",
        allowed_email_domains=["vdtc.co.in"],
        allowed_origins=["https://vdtc.co.in", "https://www.vdtc.co.in"],
        setup_complete=True,
    )


@pytest.fixture
def other_company(db):
    from apps.companies.models import Company

    return Company.objects.create(
        name="Vite Knowledge Pvt. Ltd.",
        slug="vite",
        code="VITE",
        allowed_email_domains=["vite.co.in"],
        allowed_origins=["https://vite.co.in"],
        setup_complete=True,
    )


@pytest.fixture
def department(company):
    from apps.masters.models import Department

    return Department.objects.create(company=company, name="Audit", code="AUD")


@pytest.fixture
def make_user(db):
    """``make_user(email=None, *, company=None, roles=(), departments=(), is_technical_admin=...)``.

    Given a company, the user becomes an active member (the first membership is the default one).
    """
    from apps.accounts.models import CompanyMembership, User

    counter = itertools.count(1)

    def factory(email=None, *, company=None, roles=(), departments=(), is_technical_admin=False):
        n = next(counter)
        domain = (
            company.allowed_email_domains[0]
            if company and company.allowed_email_domains
            else "example.test"
        )
        user = User.objects.create_user(
            email or f"user{n}@{domain}",
            TEST_PASSWORD,
            full_name=f"Test User {n}",
            employee_id=f"EMP{n:04d}",
            is_technical_admin=is_technical_admin,
        )
        if company is not None:
            membership = CompanyMembership.objects.create(
                user=user,
                company=company,
                roles=list(roles),
                is_default=not CompanyMembership.objects.filter(
                    user=user, is_default=True
                ).exists(),
            )
            if departments:
                membership.departments.set(departments)
        return user

    return factory


@pytest.fixture
def tech_admin(make_user):
    return make_user("tech.admin@vite.co.in", is_technical_admin=True)


@pytest.fixture
def hr_admin(make_user, company):
    return make_user(company=company, roles=["hr_admin"])


@pytest.fixture
def recruiter(make_user, company):
    return make_user(company=company, roles=["recruiter"])


@pytest.fixture
def hiring_manager(make_user, company, department):
    return make_user(company=company, roles=["hiring_manager"], departments=[department])


@pytest.fixture
def panel_user(make_user, company):
    return make_user(company=company, roles=["panel_member"])


@pytest.fixture
def outsider(make_user, other_company):
    """An HR admin of the *other* company only: must never see ``company`` data."""
    return make_user(company=other_company, roles=["hr_admin"])


@pytest.fixture
def api(db):
    """``api(user) -> APIClient`` signed in with a real access token and AuthSession.

    Writes get a fresh ``Idempotency-Key`` automatically; pass ``HTTP_IDEMPOTENCY_KEY=...`` to
    test replays.
    """
    return client_for


@pytest.fixture
def anon_api(db):
    return anonymous_client()


@pytest.fixture
def ctx_for(db):
    """``ctx_for(user, company)`` -> the CompanyContext the API would build for that request."""
    from core.tenancy import build_context

    return build_context


class _MailOutbox:
    """Live view of the OutboundMessage table, oldest first."""

    def all(self):
        from core.models import OutboundMessage

        return list(OutboundMessage.objects.order_by("queued_at", "id"))

    def for_type(self, email_type: str):
        return [m for m in self.all() if m.email_type == email_type]

    def __iter__(self):
        return iter(self.all())

    def __len__(self):
        return len(self.all())

    def __getitem__(self, index):
        return self.all()[index]

    @property
    def last(self):
        rows = self.all()
        return rows[-1] if rows else None


@pytest.fixture
def mail_outbox(db):
    return _MailOutbox()


@pytest.fixture
def on_commit(django_capture_on_commit_callbacks):
    """``with on_commit(): ...`` runs the ``transaction.on_commit`` callbacks queued inside."""

    def runner():
        return django_capture_on_commit_callbacks(execute=True)

    return runner


@pytest.fixture
def freeze_ist():
    """``freeze_ist("30-11-2026 10:00")`` freezes the clock at that IST time until the test ends."""
    import time_machine

    travellers = []

    def freeze(text: str):
        moment = dt.datetime.strptime(text, "%d-%m-%Y %H:%M").replace(tzinfo=IST)
        traveller = time_machine.travel(moment, tick=False)
        traveller.start()
        travellers.append(traveller)
        return moment

    yield freeze
    for traveller in reversed(travellers):
        traveller.stop()
