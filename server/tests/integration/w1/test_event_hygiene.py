"""C6 (U18): the event log and the logs, checked against the W1 flows.

* every mutation in the flows wrote an event, with the actor and the IP of the request;
* no password, token, cookie, OTP or search text appears in any event payload or log line;
* the access log names query parameters only (AS-54), so ``?search=`` never reaches a log.
"""

from __future__ import annotations

import logging

import pytest

from core.models import Event
from core.testing.fixtures import TEST_PASSWORD
from tests.integration.w1.test_permission_matrix import SENDER_SECRET, SMTP_SECRET

SEARCH_NEEDLE = "u18-private-needle-5521"
ADMIN_LOCK = "u18-typed-wrong-password-88"


def _flow(client, company, tech_admin):
    """Mutations of the W1 flows, one request each. Returns [(label, response, expected type)]."""
    base = f"/api/v1/c/{company.slug}"
    steps = []

    def run(label, resp, expected):
        steps.append((label, resp, expected))
        return resp

    run(
        "settings",
        client.patch(f"{base}/settings", {"name": "VDTC (U18 hygiene)"}, format="json"),
        "companies.company.updated",
    )
    run(
        "domains",
        # a real change (the fixture already lists vdtc.co.in): an unchanged save writes no event
        client.put(
            f"{base}/allowed-domains", {"domains": ["vdtc.co.in", "vdtc-mail.co.in"]}, format="json"
        ),
        "companies.allowed_domains.updated",
    )
    smtp = {
        "smtp": {
            "host": "smtp.vdtc.co.in",
            "port": 587,
            "security": "starttls",
            "username": "mailer@vdtc.co.in",
            "password": SMTP_SECRET,
        },
        "imap": {
            "host": "imap.vdtc.co.in",
            "port": 993,
            "security": "ssl",
            "username": "mailer@vdtc.co.in",
            "password": SMTP_SECRET,
            "sentFolder": "Sent",
        },
    }
    run("smtp save", client.put(f"{base}/smtp", smtp, format="json"), "companies.smtp.updated")
    run("smtp test", client.post(f"{base}/smtp/test", format="json"), "companies.smtp.tested")
    created = run(
        "sender create",
        client.post(
            f"{base}/senders",
            {
                "fromName": "VDTC Careers",
                "fromEmail": "careers@vdtc.co.in",
                "loginUsername": "careers@vdtc.co.in",
                "loginPassword": SENDER_SECRET,
            },
            format="json",
        ),
        "companies.sender.created",
    )
    sender_id = created.json()["id"] if created.status_code == 201 else None
    if sender_id:
        run(
            "sender test",
            client.post(f"{base}/senders/{sender_id}/test", format="json"),
            "companies.sender.tested",
        )
        run(
            "sender default",
            client.post(f"{base}/senders/{sender_id}/default", format="json"),
            "companies.sender.made_default",
        )
    dept = run(
        "department create",
        client.post(
            f"{base}/masters/departments", {"name": "Hygiene", "code": "HYG"}, format="json"
        ),
        "masters.department.created",
    )
    if dept.status_code == 201:
        dept_id = dept.json()["id"]
        run(
            "department edit",
            client.patch(
                f"{base}/masters/departments/{dept_id}", {"name": "Hygiene 2"}, format="json"
            ),
            "masters.department.updated",
        )
        run(
            "department deactivate",
            client.post(
                f"{base}/masters/departments/{dept_id}/deactivate",
                {"reason": "Unit closed"},
                format="json",
            ),
            "masters.department.deactivated",
        )
    return steps


@pytest.fixture
def flow(api, tech_admin, co_a):
    return _flow(api(tech_admin), co_a, tech_admin)


def test_every_mutation_wrote_an_event_with_the_actor_and_the_ip(flow, tech_admin, co_a):
    for label, resp, expected in flow:
        assert resp.status_code in (200, 201, 202, 204), (
            f"{label}: {resp.status_code} {resp.content[:200]!r}"
        )
        matches = Event.objects.filter(event_type=expected)
        assert matches.exists(), f"{label}: no '{expected}' event"
        event = matches.order_by("-occurred_at").first()
        assert event.actor_id == tech_admin.pk, label
        assert event.ip == "127.0.0.1", label
        assert event.company_id == co_a.pk, label


def test_no_secret_reaches_an_event_payload(flow):
    for event in Event.objects.all():
        text = f"{event.payload} {event.actor_label} {event.user_agent}"
        for secret in (SMTP_SECRET, SENDER_SECRET, TEST_PASSWORD):
            assert secret not in text, f"{secret[:6]}... in {event.event_type}"


def test_the_login_flow_leaves_no_password_or_token_in_events_or_logs(anon_api, hr_admin, caplog):
    caplog.set_level(logging.DEBUG)
    failed = anon_api.post(
        "/api/v1/auth/login", {"email": hr_admin.email, "password": ADMIN_LOCK}, format="json"
    )
    assert failed.status_code == 400
    ok = anon_api.post(
        "/api/v1/auth/login", {"email": hr_admin.email, "password": TEST_PASSWORD}, format="json"
    )
    token = ok.json()["accessToken"]
    anon_api.post("/api/v1/auth/refresh", format="json")
    anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    anon_api.post("/api/v1/auth/logout", format="json")
    raw_cookie = ok.cookies["hrms_rt"].value

    for text in (caplog.text, *(str(e.payload) for e in Event.objects.all())):
        for secret in (ADMIN_LOCK, TEST_PASSWORD, token, raw_cookie):
            assert secret not in text


def test_the_flow_logs_never_hold_a_secret(flow, caplog, api, tech_admin, co_a):
    caplog.set_level(logging.DEBUG)
    _flow(api(tech_admin), co_a, tech_admin)  # run the flow again under log capture
    for secret in (SMTP_SECRET, SENDER_SECRET, TEST_PASSWORD):
        assert secret not in caplog.text


def test_search_text_is_never_logged_or_stored(api, tech_admin, co_a, caplog):
    caplog.set_level(logging.DEBUG)
    resp = api(tech_admin).get(
        f"/api/v1/c/{co_a.slug}/masters/departments", {"search": SEARCH_NEEDLE}
    )
    assert resp.status_code == 200
    assert SEARCH_NEEDLE not in caplog.text
    for event in Event.objects.all():
        assert SEARCH_NEEDLE not in str(event.payload)
    # the parameter's name may be logged (AS-54), never its value
    assert "search" in caplog.text


def test_a_failed_login_is_recorded_without_the_password_it_was_given(anon_api, hr_admin, caplog):
    caplog.set_level(logging.DEBUG)
    anon_api.post(
        "/api/v1/auth/login", {"email": hr_admin.email, "password": ADMIN_LOCK}, format="json"
    )
    event = Event.objects.filter(event_type="auth.login_failed").first()
    assert event is not None
    assert ADMIN_LOCK not in str(event.payload)
    assert ADMIN_LOCK not in caplog.text
