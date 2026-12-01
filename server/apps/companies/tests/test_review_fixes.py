"""Fixes from the U05 review (M1, L3, L4, L5, L6; M2 is the unconditional seed test)."""

import pytest
from django.db import connection

from apps.companies import registrations
from apps.companies.integrations import hostguard
from apps.companies.models import Company, SenderAddress
from apps.companies.services import senders as sender_service
from apps.companies.tests import fakes
from apps.companies.tests.test_hostguard import fake_resolver
from core.messaging import registry
from core.models import OutboundMessage

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _messaging_registrations():
    registry.reset_for_tests()
    registrations.register_messaging()
    yield
    registry.reset_for_tests()
    registrations.register_messaging()


def url(company, tail):
    return f"/api/v1/c/{company.slug}/{tail}"


# --- L3: no snake_case workaround any more ---


def test_brand_tokens_accept_camel_case_and_refuse_snake_case(api, tech_admin, company):
    client = api(tech_admin)
    ok = client.patch(url(company, "settings"), {"brandTokens": {"headingFont": "Inter"}})
    assert ok.status_code == 200 and ok.json()["brandTokens"]["headingFont"] == "Inter"
    bad = client.patch(url(company, "settings"), {"brandTokens": {"heading_font": "Inter"}})
    assert bad.status_code == 400 and "brandTokens" in bad.json()["fieldErrors"]


# --- L4: NAT64 and 6to4 hide an IPv4 address ---


@pytest.mark.parametrize(
    "address",
    ["64:ff9b::7f00:1", "64:ff9b::a00:5", "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "2002:a00:5::",
     "2002:a9fe:a9fe::", "2002:c0a8:101::"],
)  # fmt: skip
def test_prod_refuses_internal_ipv4_hidden_in_nat64_and_6to4(settings, monkeypatch, address):
    settings.IS_PROD = True
    settings.ALLOW_PRIVATE_MAIL_HOSTS = False
    fake_resolver(monkeypatch, address)
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.resolve_checked("mail.example.com", 587)


@pytest.mark.parametrize("address", ["64:ff9b::5db8:d822", "2002:5db8:d822::"])
def test_prod_allows_public_ipv4_hidden_in_nat64_and_6to4(settings, monkeypatch, address):
    settings.IS_PROD = True
    fake_resolver(monkeypatch, address)
    assert hostguard.resolve_checked("mail.example.com", 587)


def test_literal_nat64_host_is_refused_at_save_time(settings):
    settings.IS_PROD = True
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.check_host_syntax("64:ff9b::7f00:1")


# --- L6: editing the default sender's address or login clears the default ---


def make_default(api, tech_admin, company, monkeypatch):
    fakes.install(monkeypatch)
    client = api(tech_admin)
    sender = client.post(
        url(company, "senders"), {"fromName": "C", "fromEmail": "careers@vdtc.co.in"}
    ).json()
    assert client.post(url(company, f"senders/{sender['id']}/test")).status_code == 200
    assert client.post(url(company, f"senders/{sender['id']}/default")).status_code == 200
    return client, sender


def test_editing_the_default_senders_address_clears_the_default(
    api, tech_admin, company, monkeypatch
):
    client, sender = make_default(api, tech_admin, company, monkeypatch)
    Company.objects.filter(pk=company.pk).update(setup_complete=True)
    resp = client.patch(url(company, f"senders/{sender['id']}"), {"fromEmail": "hr@vdtc.co.in"})
    body = resp.json()
    assert resp.status_code == 200 and body["isDefault"] is False and body["lastTestOk"] is None
    company.refresh_from_db()
    assert company.setup_complete is False
    assert client.get(url(company, "setup-status")).json()["missing"] == ["SMTP", "SENDER"]
    # the company must re-test and pick a default again
    assert client.post(url(company, f"senders/{sender['id']}/default")).status_code == 400
    client.post(url(company, f"senders/{sender['id']}/test"))
    assert client.post(url(company, f"senders/{sender['id']}/default")).status_code == 200


def test_editing_the_default_senders_login_clears_the_default(
    api, tech_admin, company, monkeypatch
):
    client, sender = make_default(api, tech_admin, company, monkeypatch)
    resp = client.patch(
        url(company, f"senders/{sender['id']}"),
        {"loginUsername": "box", "loginPassword": "Some-Pw-Value-1"},
    )
    assert resp.json()["isDefault"] is False


def test_a_display_name_edit_keeps_the_default(api, tech_admin, company, monkeypatch):
    client, sender = make_default(api, tech_admin, company, monkeypatch)
    resp = client.patch(url(company, f"senders/{sender['id']}"), {"fromName": "Careers Team"})
    assert resp.json()["isDefault"] is True and resp.json()["lastTestOk"] is True


# --- L5: a Test result is saved only if the sender was not edited meanwhile ---


def test_result_of_a_test_is_dropped_when_the_sender_changed_during_it(
    api, tech_admin, company, monkeypatch
):
    client = api(tech_admin)
    sender = client.post(
        url(company, "senders"), {"fromName": "C", "fromEmail": "careers@vdtc.co.in"}
    ).json()
    real_deliver = sender_service.deliver

    def edit_then_deliver(message_id):
        row = SenderAddress.objects.get(pk=sender["id"])
        row.from_name = "Edited meanwhile"
        row.save()  # moves updated_at
        return real_deliver(message_id)

    monkeypatch.setattr(sender_service, "deliver", edit_then_deliver)
    resp = client.post(url(company, f"senders/{sender['id']}/test"))
    assert resp.status_code == 200 and resp.json()["ok"] is True and resp.json()["saved"] is False
    stored = SenderAddress.objects.get(pk=sender["id"])
    assert stored.last_test_ok is None and stored.last_tested_at is None


def test_an_undisturbed_test_is_saved(api, tech_admin, company):
    client = api(tech_admin)
    sender = client.post(
        url(company, "senders"), {"fromName": "C", "fromEmail": "careers@vdtc.co.in"}
    ).json()
    resp = client.post(url(company, f"senders/{sender['id']}/test"))
    assert resp.json()["saved"] is True
    assert SenderAddress.objects.get(pk=sender["id"]).last_test_ok is True


# --- M1: no mail is sent inside a database transaction ---


@pytest.mark.django_db(transaction=True)
def test_the_test_mail_is_delivered_outside_any_transaction_and_once(
    api, tech_admin, company, monkeypatch
):
    client = api(tech_admin)
    sender = client.post(
        url(company, "senders"), {"fromName": "C", "fromEmail": "careers@vdtc.co.in"}
    ).json()
    real_deliver = sender_service.deliver
    seen = {}

    def checked_deliver(message_id):
        seen["in_transaction"] = connection.in_atomic_block
        # nothing else (a worker) may have taken the message: it is still waiting for this call
        seen["state"] = OutboundMessage.objects.get(pk=message_id).state
        return real_deliver(message_id)

    monkeypatch.setattr(sender_service, "deliver", checked_deliver)
    resp = client.post(url(company, f"senders/{sender['id']}/test"))
    assert resp.status_code == 200 and resp.json()["ok"] is True
    assert seen == {"in_transaction": False, "state": "queued"}
    assert OutboundMessage.objects.count() == 1
    from django.core import mail

    assert len(mail.outbox) == 1  # sent once, by this call


# --- M2: seeding employment types needs no guard any more ---


def test_seed_companies_gives_both_companies_six_employment_types():
    from django.core.management import call_command

    from apps.masters.models import EmploymentType

    call_command("seed_companies")
    assert EmploymentType.objects.count() == 12
    call_command("seed_companies")
    assert EmploymentType.objects.count() == 12
