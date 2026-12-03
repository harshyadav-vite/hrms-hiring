"""C4 (U18): company set-up, end to end, with the stub mail transport.

domains -> SMTP (save + Test) -> sender (create + Test + default) -> setup_complete -> a job may be
published. Also: an incomplete set-up blocks publish, a change to the mail server reopens the
checklist, and every step writes an event with the actor and the IP.
"""

from __future__ import annotations

import pytest

from apps.companies.models import Company
from apps.jobs.factories import JobPostFactory
from apps.jobs.kernel import transition_job
from core import registries
from core.errors import DomainError
from core.models import Event
from core.tenancy import build_context


@pytest.fixture(autouse=True)
def _no_job_readiness_providers(monkeypatch):
    """These tests are about the company set-up gate, not job readiness: publish also re-runs every
    readiness provider (forms, checklist, test set, offer template — covered by their own units), so
    a bare factory job would fail for an unrelated reason."""
    monkeypatch.setattr(registries.job_readiness, "_items", {})


SMTP_BODY = {
    "smtp": {
        "host": "smtp.fresh.co.in",
        "port": 587,
        "security": "starttls",
        "username": "mailer@fresh.co.in",
        "password": "u18-setup-smtp-secret",
    },
    "imap": {
        "host": "imap.fresh.co.in",
        "port": 993,
        "security": "ssl",
        "username": "mailer@fresh.co.in",
        "password": "u18-setup-imap-secret",
        "sentFolder": "Sent",
    },
}


@pytest.fixture
def fresh(db):
    """A company that has not finished set-up: no domain, no mail server, no sender."""
    return Company.objects.create(
        name="Fresh Co",
        legal_name="Fresh Co Pvt. Ltd.",
        slug="u18-fresh",
        code="FRSH",
        allowed_email_domains=[],
        allowed_origins=[],
        setup_complete=False,
    )


def _publish(job, admin, company):
    ctx = build_context(admin, company)
    return transition_job(job_id=job.pk, to_state="published", ctx=ctx)


def _setup(client, base: str) -> dict:
    """Walk the checklist over HTTP; returns the created sender's id."""
    domains = client.put(f"{base}/allowed-domains", {"domains": ["fresh.co.in"]}, format="json")
    assert domains.status_code == 200, domains.content
    saved = client.put(f"{base}/smtp", SMTP_BODY, format="json")
    assert saved.status_code == 200, saved.content
    tested = client.post(f"{base}/smtp/test", format="json")
    assert tested.status_code == 200, tested.content
    assert tested.json()["ok"] is True
    created = client.post(
        f"{base}/senders",
        {"fromName": "Fresh Careers", "fromEmail": "hr@fresh.co.in"},
        format="json",
    )
    assert created.status_code == 201, created.content
    sender_id = created.json()["id"]
    sent = client.post(f"{base}/senders/{sender_id}/test", format="json")
    assert sent.status_code == 200, sent.content
    assert sent.json()["ok"] is True
    default = client.post(f"{base}/senders/{sender_id}/default", format="json")
    assert default.status_code == 200, default.content
    assert default.json()["isDefault"] is True
    return {"sender_id": sender_id}


def test_a_fresh_company_lists_every_missing_step(api, tech_admin, fresh):
    body = api(tech_admin).get(f"/api/v1/c/{fresh.slug}/setup-status").json()
    assert body["complete"] is False
    assert set(body["missing"]) == {"SMTP", "DOMAINS", "SENDER"}


def test_an_incomplete_set_up_blocks_publishing(api, tech_admin, fresh):
    job = JobPostFactory(company=fresh, state="approved")
    with pytest.raises(DomainError) as caught:
        _publish(job, tech_admin, fresh)
    assert caught.value.code == "COMPANY_SETUP_INCOMPLETE"
    job.refresh_from_db()
    assert job.state == "approved"


def test_the_checklist_completes_and_then_publishing_is_allowed(api, tech_admin, fresh):
    client = api(tech_admin)
    base = f"/api/v1/c/{fresh.slug}"
    _setup(client, base)

    status = client.get(f"{base}/setup-status").json()
    assert status["complete"] is True
    assert status["missing"] == []
    settings_body = client.get(f"{base}/settings").json()
    assert settings_body["setupComplete"] is True

    job = JobPostFactory(company=fresh, state="approved")
    published = _publish(job, tech_admin, fresh)
    assert published.state == "published"
    assert published.published_at is not None


def test_each_set_up_step_writes_an_event_with_the_actor_and_the_ip(api, tech_admin, fresh):
    client = api(tech_admin)
    base = f"/api/v1/c/{fresh.slug}"
    _setup(client, base)
    for event_type in (
        "companies.allowed_domains.updated",
        "companies.smtp.updated",
        "companies.smtp.tested",
        "companies.sender.created",
        "companies.sender.tested",
        "companies.sender.made_default",
        "companies.setup.completed",
    ):
        event = Event.objects.filter(event_type=event_type).first()
        assert event is not None, event_type
        if event_type != "companies.setup.completed":
            assert event.ip == "127.0.0.1", event_type
            assert event.actor_id == tech_admin.pk, event_type


def test_a_later_domain_removal_reopens_the_checklist_and_blocks_publishing(api, tech_admin, fresh):
    client = api(tech_admin)
    base = f"/api/v1/c/{fresh.slug}"
    _setup(client, base)
    removed = client.put(f"{base}/allowed-domains", {"domains": []}, format="json")
    assert removed.status_code == 200, removed.content

    status = client.get(f"{base}/setup-status").json()
    assert status["complete"] is False
    assert "DOMAINS" in status["missing"]
    assert "SENDER" in status["missing"], "the default sender is now on a foreign domain"
    fresh.refresh_from_db()
    assert fresh.setup_complete is False
    assert Event.objects.filter(event_type="companies.setup.reopened", subject_id=fresh.pk).exists()

    job = JobPostFactory(company=fresh, state="approved")
    with pytest.raises(DomainError) as caught:
        _publish(job, tech_admin, fresh)
    assert caught.value.code == "COMPANY_SETUP_INCOMPLETE"
    assert "SENDER" in caught.value.field_errors.get("missing", [])


def test_changing_the_mail_server_clears_its_test_and_reopens_the_checklist(api, tech_admin, fresh):
    client = api(tech_admin)
    base = f"/api/v1/c/{fresh.slug}"
    _setup(client, base)
    changed = {**SMTP_BODY, "smtp": {**SMTP_BODY["smtp"], "host": "smtp2.fresh.co.in"}}
    saved = client.put(f"{base}/smtp", changed, format="json")
    assert saved.status_code == 200, saved.content

    status = client.get(f"{base}/setup-status").json()
    assert status["complete"] is False
    assert status["missing"] == ["SMTP"]


def test_a_sender_on_a_domain_outside_the_list_cannot_be_added(api, tech_admin, fresh):
    client = api(tech_admin)
    base = f"/api/v1/c/{fresh.slug}"
    client.put(f"{base}/allowed-domains", {"domains": ["fresh.co.in"]}, format="json")
    resp = client.post(
        f"{base}/senders", {"fromName": "Nope", "fromEmail": "hr@other.co.in"}, format="json"
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "SENDER_DOMAIN_NOT_ALLOWED"


def test_a_sender_must_pass_a_test_before_it_becomes_the_default(api, tech_admin, fresh):
    client = api(tech_admin)
    base = f"/api/v1/c/{fresh.slug}"
    client.put(f"{base}/allowed-domains", {"domains": ["fresh.co.in"]}, format="json")
    sender_id = client.post(
        f"{base}/senders",
        {"fromName": "Untested", "fromEmail": "untested@fresh.co.in"},
        format="json",
    ).json()["id"]
    resp = client.post(f"{base}/senders/{sender_id}/default", format="json")
    assert resp.status_code == 400
    assert resp.json()["code"] == "SENDER_NOT_TESTED"


def test_editing_the_default_senders_address_needs_a_new_test(api, tech_admin, fresh):
    """A passed Test belongs to one address. Moving the default sender to another address must
    not keep the checklist green on the strength of the old address's test."""
    client = api(tech_admin)
    base = f"/api/v1/c/{fresh.slug}"
    ids = _setup(client, base)
    edited = client.patch(
        f"{base}/senders/{ids['sender_id']}",
        {"fromEmail": "moved@fresh.co.in"},
        format="json",
    )
    assert edited.status_code == 200, edited.content
    status = client.get(f"{base}/setup-status").json()
    assert "SENDER" in status["missing"], "a new address has not been tested"
    assert status["complete"] is False


def test_deactivating_the_default_sender_reopens_the_checklist(api, tech_admin, fresh):
    client = api(tech_admin)
    base = f"/api/v1/c/{fresh.slug}"
    ids = _setup(client, base)
    off = client.post(
        f"{base}/senders/{ids['sender_id']}/deactivate", {"reason": "Retired"}, format="json"
    )
    assert off.status_code == 200, off.content
    status = client.get(f"{base}/setup-status").json()
    assert "SENDER" in status["missing"]
    assert status["complete"] is False
