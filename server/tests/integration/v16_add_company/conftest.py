"""Fixtures for the v1.6 add-company integration tests (U43).

``vdtc`` is the company fixture seeded like production VDTC (every master kind, stages, email and
offer templates). ``demo`` is "Demo Co", created through the admin API by copying VDTC. ``third`` is
a third company, also created through the API, for the isolation sweep.
"""

from __future__ import annotations

import pytest

from apps.companies.models import Company
from tests.integration.v16_add_company.helpers import (
    ADMIN,
    DEMO,
    THIRD,
    company_payload,
    demo_payload,
    ok,
    seed_vdtc,
)


@pytest.fixture
def vdtc(company):
    seed_vdtc(company)
    return company


@pytest.fixture
def demo_hr(make_user):
    """The person the wizard names as Demo Co's HR admin (not yet a member when created)."""
    return make_user(email="hr.demo@demo-co.example.com")


@pytest.fixture
def demo(api, tech_admin, vdtc, demo_hr):
    """Demo Co created through the API (copies VDTC) with its HR admin assigned."""
    body = demo_payload(members=[{"userId": str(demo_hr.pk), "roles": ["hr_admin"]}])
    ok(api(tech_admin).post(ADMIN, body), 201)
    return Company.objects.get(slug=DEMO["slug"])


@pytest.fixture
def third(api, tech_admin, vdtc):
    """A third company created through the API with no masters (fresh defaults only)."""
    body = company_payload(THIRD["slug"], THIRD["code"], THIRD["name"])
    ok(api(tech_admin).post(ADMIN, body), 201)
    return Company.objects.get(slug=THIRD["slug"])


@pytest.fixture
def third_hr(third, make_user):
    return make_user(company=third, roles=["hr_admin"], email="hr.third@third-co.example.com")


@pytest.fixture(autouse=True)
def stub_mail_server_tests(monkeypatch):
    """The SMTP / IMAP "Test" buttons would reach the network: stub them (a passing stub transport)."""
    from apps.companies.integrations import imap, smtp

    monkeypatch.setattr(smtp, "test_smtp", lambda **kwargs: (True, "stub transport accepted"))
    monkeypatch.setattr(imap, "test_imap", lambda **kwargs: (True, "stub mailbox selected"))
