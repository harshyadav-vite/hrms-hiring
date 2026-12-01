import pytest

from apps.companies import registrations, selectors
from apps.companies.models import Company, SenderAddress
from apps.companies.tests import fakes
from apps.companies.tests.fakes import IMAP_PASSWORD, SMTP_PASSWORD
from core.errors import Conflict
from core.messaging import registry
from core.models import Event
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _messaging_registrations():
    registry.reset_for_tests()
    registrations.register_messaging()
    yield
    registry.reset_for_tests()
    registrations.register_messaging()


@pytest.fixture
def fresh(company):
    """VDTC with nothing set up yet (the shared fixture starts complete)."""
    Company.objects.filter(pk=company.pk).update(setup_complete=False, allowed_email_domains=[])
    company.refresh_from_db()
    return company


def url(company, tail):
    return f"/api/v1/c/{company.slug}/{tail}"


def smtp_body():
    return {
        "smtp": {"host": "smtp.example.com", "port": 587, "security": "starttls",
                 "username": "m@vdtc.co.in", "password": SMTP_PASSWORD},
        "imap": {"host": "imap.example.com", "port": 993, "security": "ssl",
                 "sentFolder": "Sent", "username": "", "password": IMAP_PASSWORD},
    }  # fmt: skip


def status(client, company):
    return client.get(url(company, "setup-status")).json()


def complete_everything(client, company, monkeypatch):
    fakes.install(monkeypatch)
    assert (
        client.put(url(company, "allowed-domains"), {"domains": ["vdtc.co.in"]}).status_code == 200
    )
    assert client.put(url(company, "smtp"), smtp_body()).status_code == 200
    assert client.post(url(company, "smtp/test")).status_code == 200
    sender = client.post(
        url(company, "senders"), {"fromName": "C", "fromEmail": "careers@vdtc.co.in"}
    ).json()
    assert client.post(url(company, f"senders/{sender['id']}/test")).status_code == 200
    assert client.post(url(company, f"senders/{sender['id']}/default")).status_code == 200
    return sender


def test_each_missing_step_is_reported(api, tech_admin, fresh, monkeypatch):
    client = api(tech_admin)
    fakes.install(monkeypatch)
    got = status(client, fresh)
    assert got["complete"] is False and got["missing"] == ["SMTP", "DOMAINS", "SENDER"]
    client.put(url(fresh, "allowed-domains"), {"domains": ["vdtc.co.in"]})
    assert status(client, fresh)["missing"] == ["SMTP", "SENDER"]
    client.put(url(fresh, "smtp"), smtp_body())
    assert status(client, fresh)["smtpOk"] is False  # saved but never tested
    client.post(url(fresh, "smtp/test"))
    assert status(client, fresh)["missing"] == ["SENDER"]
    sender = client.post(
        url(fresh, "senders"), {"fromName": "C", "fromEmail": "careers@vdtc.co.in"}
    ).json()
    assert status(client, fresh)["senderOk"] is False  # exists, no default yet
    client.post(url(fresh, f"senders/{sender['id']}/test"))
    assert status(client, fresh)["senderOk"] is False  # tested but not the default
    client.post(url(fresh, f"senders/{sender['id']}/default"))
    got = status(client, fresh)
    assert got == {
        **got,
        "complete": True,
        "missing": [],
        "smtpOk": True,
        "domainsOk": True,
        "senderOk": True,
    }
    fresh.refresh_from_db()
    assert fresh.setup_complete is True
    assert Event.objects.filter(event_type="companies.setup.completed", company=fresh).count() == 1
    assert selectors.require_setup_complete(fresh) is None


def test_deactivating_the_default_sender_makes_setup_incomplete(
    api, tech_admin, fresh, monkeypatch
):
    client = api(tech_admin)
    sender = complete_everything(client, fresh, monkeypatch)
    client.post(url(fresh, f"senders/{sender['id']}/deactivate"))
    assert status(client, fresh)["missing"] == ["SENDER"]
    fresh.refresh_from_db()
    assert fresh.setup_complete is False
    assert Event.objects.filter(event_type="companies.setup.reopened", company=fresh).count() == 1
    with pytest.raises(Conflict) as caught:
        selectors.require_setup_complete(fresh)
    assert caught.value.code == "COMPANY_SETUP_INCOMPLETE" and caught.value.http_status == 409
    assert "SENDER" in caught.value.field_errors["missing"]
    # reactivating alone is not enough: it is no longer the default
    client.post(url(fresh, f"senders/{sender['id']}/activate"))
    assert status(client, fresh)["senderOk"] is False
    client.post(url(fresh, f"senders/{sender['id']}/default"))
    assert status(client, fresh)["complete"] is True


def test_removing_the_sender_domain_reopens_setup(api, tech_admin, fresh, monkeypatch):
    client = api(tech_admin)
    complete_everything(client, fresh, monkeypatch)
    client.put(url(fresh, "allowed-domains"), {"domains": ["other.example.org"]})
    got = status(client, fresh)
    assert got["domainsOk"] is True and got["senderOk"] is False and got["complete"] is False


def test_changing_smtp_settings_requires_a_new_test(api, tech_admin, fresh, monkeypatch):
    client = api(tech_admin)
    complete_everything(client, fresh, monkeypatch)
    data = smtp_body()
    data["smtp"]["host"] = "smtp2.example.com"
    client.put(url(fresh, "smtp"), data)
    assert status(client, fresh)["missing"] == ["SMTP"]
    client.post(url(fresh, "smtp/test"))
    assert status(client, fresh)["complete"] is True


def test_a_failed_smtp_test_blocks_setup(api, tech_admin, fresh, monkeypatch):
    client = api(tech_admin)
    complete_everything(client, fresh, monkeypatch)
    fakes.install(monkeypatch, smtp_error=fakes.AUTH_ERROR)
    assert client.post(url(fresh, "smtp/test")).status_code == 400
    assert "SMTP" in status(client, fresh)["missing"]
    fresh.refresh_from_db()
    assert fresh.setup_complete is False


def test_recompute_does_not_move_the_settings_concurrency_token(
    api, tech_admin, fresh, monkeypatch
):
    client = api(tech_admin)
    fakes.install(monkeypatch)
    client.put(url(fresh, "allowed-domains"), {"domains": ["vdtc.co.in"]})
    token = client.get(url(fresh, "settings")).json()["updatedAt"]
    client.put(url(fresh, "smtp"), smtp_body())
    client.post(url(fresh, "smtp/test"))
    sender = client.post(
        url(fresh, "senders"), {"fromName": "C", "fromEmail": "careers@vdtc.co.in"}
    ).json()
    client.post(url(fresh, f"senders/{sender['id']}/test"))
    client.post(url(fresh, f"senders/{sender['id']}/default"))
    after = client.get(url(fresh, "settings")).json()
    assert (
        after["setupComplete"] is True and after["updatedAt"] == token
    )  # an open edit form stays valid


def test_require_setup_complete_trusts_the_stored_flag(company):
    """The shared fixture has setup_complete=True with nothing else configured: consumers rely on it."""
    selectors.require_setup_complete(company)
    Company.objects.filter(pk=company.pk).update(setup_complete=False)
    with pytest.raises(Conflict):
        selectors.require_setup_complete(company)


def test_setup_status_is_readable_by_every_member_and_nobody_else(
    api, hr_admin, recruiter, hiring_manager, panel_user, outsider, company, anon_api
):
    for user in (hr_admin, recruiter, hiring_manager, panel_user):
        resp = api(user).get(url(company, "setup-status"))
        assert resp.status_code == 200
        assert set(resp.json()) >= {"complete", "smtpOk", "domainsOk", "senderOk", "missing"}
    assert_problem(api(outsider).get(url(company, "setup-status")), 403, "COMPANY_ACCESS_DENIED")
    assert anon_api.get(url(company, "setup-status")).status_code == 401


def test_status_never_contains_secrets(api, tech_admin, fresh, monkeypatch):
    client = api(tech_admin)
    complete_everything(client, fresh, monkeypatch)
    text = client.get(url(fresh, "setup-status")).content.decode()
    assert SMTP_PASSWORD not in text and IMAP_PASSWORD not in text
    assert SenderAddress.objects.count() == 1
