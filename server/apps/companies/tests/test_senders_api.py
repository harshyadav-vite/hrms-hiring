import json

import pytest
from django.db import IntegrityError, transaction

from apps.companies import registrations
from apps.companies.models import SenderAddress
from apps.companies.tests import fakes
from apps.companies.tests.fakes import IMAP_PASSWORD, SMTP_PASSWORD
from core.messaging import registry
from core.models import Event, OutboundMessage
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

LOGIN_PASSWORD = "Sender-Login-Pw-321"  # test-only value


@pytest.fixture(autouse=True)
def _messaging_registrations():
    """Core's own tests reset the registry; make sure ours is in place for these tests."""
    registry.reset_for_tests()
    registrations.register_messaging()
    yield
    registry.reset_for_tests()
    registrations.register_messaging()


def url(company, tail="senders"):
    return f"/api/v1/c/{company.slug}/{tail}"


def make(client, company, email="careers@vdtc.co.in", name="VDTC Careers", **extra):
    resp = client.post(url(company), {"fromName": name, "fromEmail": email, **extra})
    assert resp.status_code == 201, resp.content
    return resp.json()


def smtp_body():
    return {
        "smtp": {
            "host": "smtp.example.com", "port": 587, "security": "starttls",
            "username": "mailer@vdtc.co.in", "password": SMTP_PASSWORD,
        },
        "imap": {
            "host": "imap.example.com", "port": 993, "security": "ssl",
            "sentFolder": "Sent", "username": "", "password": IMAP_PASSWORD,
        },
    }  # fmt: skip


def mark_tested(sender_id, ok=True):
    SenderAddress.objects.filter(pk=sender_id).update(last_test_ok=ok)


# --- create / edit / domain rule ---


def test_create_lists_and_never_returns_the_login_password(api, tech_admin, company):
    client = api(tech_admin)
    created = make(client, company, loginUsername="careers-login", loginPassword=LOGIN_PASSWORD)
    assert created["passwordSet"] is True and "loginPassword" not in created
    listing = client.get(url(company))
    assert listing.json()["count"] == 1
    for resp in (listing, client.get(url(company, f"senders/{created['id']}"))):
        assert LOGIN_PASSWORD not in resp.content.decode()
    ev = Event.objects.filter(event_type="companies.sender.created").get()
    assert LOGIN_PASSWORD not in json.dumps(ev.payload)


def test_idempotent_replay_has_no_secret(api, tech_admin, company):
    client = api(tech_admin)
    payload = {
        "fromName": "A",
        "fromEmail": "a@vdtc.co.in",
        "loginUsername": "x",
        "loginPassword": LOGIN_PASSWORD,
    }
    first = client.post(url(company), payload, HTTP_IDEMPOTENCY_KEY="sender-key-0001")
    replay = client.post(url(company), payload, HTTP_IDEMPOTENCY_KEY="sender-key-0001")
    assert first.status_code == replay.status_code == 201
    assert replay["Idempotent-Replay"] == "true"
    assert SenderAddress.objects.count() == 1
    assert LOGIN_PASSWORD not in (first.content + replay.content).decode()
    from core.models import IdempotencyRecord

    assert all(
        LOGIN_PASSWORD not in json.dumps(r.response_body) for r in IdempotencyRecord.objects.all()
    )


def test_login_password_is_encrypted_at_rest(api, tech_admin, company):
    from django.db import connection

    make(api(tech_admin), company, loginUsername="u", loginPassword=LOGIN_PASSWORD)
    with connection.cursor() as cursor:
        cursor.execute("select login_password from companies_senderaddress")
        assert LOGIN_PASSWORD.encode() not in bytes(cursor.fetchone()[0])
    assert SenderAddress.objects.get().login_password == LOGIN_PASSWORD


def test_domain_outside_allowed_domains_refused(api, tech_admin, company):
    client = api(tech_admin)
    for email in (
        "hr@gmail.com",
        "hr@mail.vdtc.co.in",
        "hr@vdtc.co.in.evil.com",
        "hr@vdtc.co.im",
        "hr@notvdtc.co.in",
    ):
        resp = client.post(url(company), {"fromName": "X", "fromEmail": email})
        problem = assert_problem(resp, 400, "SENDER_DOMAIN_NOT_ALLOWED")
        assert "fromEmail" in problem["fieldErrors"], email
    assert SenderAddress.objects.count() == 0


def test_email_is_normalised_and_unique_per_company(api, tech_admin, company):
    client = api(tech_admin)
    made = make(client, company, email="  Careers@VDTC.co.in ")
    assert made["fromEmail"] == "careers@vdtc.co.in"
    resp = client.post(url(company), {"fromName": "Dup", "fromEmail": "CAREERS@vdtc.co.in"})
    assert resp.status_code == 400 and "fromEmail" in resp.json()["fieldErrors"]
    resp = client.post(url(company), {"fromName": "Bad", "fromEmail": "not-an-email"})
    assert resp.status_code == 400


def test_dev_domain_exception_only_outside_production(api, tech_admin, company, settings):
    client = api(tech_admin)
    settings.DEV_EXTRA_SENDER_DOMAINS = ["testbox.example"]
    make(client, company, email="me@testbox.example", name="Dev")
    settings.IS_PROD = True
    resp = client.post(url(company), {"fromName": "P", "fromEmail": "p@testbox.example"})
    assert_problem(resp, 400, "SENDER_DOMAIN_NOT_ALLOWED")


def test_edit_resets_the_test_when_the_address_changes(api, tech_admin, company):
    client = api(tech_admin)
    made = make(client, company)
    mark_tested(made["id"])
    r = client.patch(url(company, f"senders/{made['id']}"), {"fromName": "New Name"})
    assert r.json()["lastTestOk"] is True  # a display-name change keeps the test
    r = client.patch(url(company, f"senders/{made['id']}"), {"fromEmail": "hr@vdtc.co.in"})
    assert r.status_code == 200 and r.json()["lastTestOk"] is None
    r = client.patch(url(company, f"senders/{made['id']}"), {"fromEmail": "x@gmail.com"})
    assert_problem(r, 400, "SENDER_DOMAIN_NOT_ALLOWED")
    stale = client.patch(
        url(company, f"senders/{made['id']}"),
        {"fromName": "Z", "expectedUpdatedAt": "2020-01-01T00:00:00Z"},
    )
    assert_problem(stale, 409, "STALE_WRITE")


def test_edit_twice_is_a_no_op(api, tech_admin, company):
    client = api(tech_admin)
    made = make(client, company)
    for _ in range(2):
        client.patch(url(company, f"senders/{made['id']}"), {"fromName": "Same"})
    assert Event.objects.filter(event_type="companies.sender.updated").count() == 1


# --- default ---


def test_untested_sender_cannot_be_default(api, tech_admin, company):
    client = api(tech_admin)
    made = make(client, company)
    resp = client.post(url(company, f"senders/{made['id']}/default"))
    assert_problem(resp, 400, "SENDER_NOT_TESTED")
    mark_tested(made["id"], ok=False)
    assert_problem(
        client.post(url(company, f"senders/{made['id']}/default")), 400, "SENDER_NOT_TESTED"
    )


def test_one_default_and_running_twice(api, tech_admin, company):
    client = api(tech_admin)
    a = make(client, company, email="a@vdtc.co.in", name="A")
    b = make(client, company, email="b@vdtc.co.in", name="B")
    mark_tested(a["id"])
    mark_tested(b["id"])
    assert client.post(url(company, f"senders/{a['id']}/default")).json()["isDefault"] is True
    assert client.post(url(company, f"senders/{a['id']}/default")).status_code == 200  # runs twice
    assert Event.objects.filter(event_type="companies.sender.made_default").count() == 1
    client.post(url(company, f"senders/{b['id']}/default"))
    assert list(
        SenderAddress.objects.filter(is_default=True).values_list("from_email", flat=True)
    ) == ["b@vdtc.co.in"]
    options = client.get(url(company, "senders/options")).json()["results"]
    assert [o["fromEmail"] for o in options] == ["b@vdtc.co.in", "a@vdtc.co.in"]  # default first


def test_database_refuses_two_defaults_and_an_inactive_default(company):
    a = SenderAddress.objects.create(
        company=company, from_name="A", from_email="a@vdtc.co.in", is_default=True
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        SenderAddress.objects.create(
            company=company, from_name="B", from_email="b@vdtc.co.in", is_default=True
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        SenderAddress.objects.filter(pk=a.pk).update(status="inactive")


def test_deactivate_clears_default_and_runs_twice(api, tech_admin, company):
    client = api(tech_admin)
    a = make(client, company)
    mark_tested(a["id"])
    client.post(url(company, f"senders/{a['id']}/default"))
    r = client.post(url(company, f"senders/{a['id']}/deactivate"), {"reason": "left"})
    assert (
        r.status_code == 200 and r.json()["status"] == "inactive" and r.json()["isDefault"] is False
    )
    assert_problem(
        client.post(url(company, f"senders/{a['id']}/deactivate")), 409, "STATE_NOT_ALLOWED"
    )
    assert client.get(url(company, "senders/options")).json()["results"] == []
    assert_problem(
        client.post(url(company, f"senders/{a['id']}/default")), 409, "STATE_NOT_ALLOWED"
    )
    assert client.post(url(company, f"senders/{a['id']}/activate")).json()["status"] == "active"
    assert_problem(
        client.post(url(company, f"senders/{a['id']}/activate")), 409, "STATE_NOT_ALLOWED"
    )


def test_list_filters_and_search(api, tech_admin, company):
    client = api(tech_admin)
    a = make(client, company, email="a@vdtc.co.in", name="Alpha")
    make(client, company, email="b@vdtc.co.in", name="Beta")
    client.post(url(company, f"senders/{a['id']}/deactivate"))
    assert client.get(url(company) + "?status=inactive").json()["count"] == 1
    assert client.get(url(company) + "?search=beta").json()["count"] == 1


# --- test send through the real pipeline ---


def test_sender_test_creates_an_outbound_message_and_records_the_result(api, tech_admin, company):
    client = api(tech_admin)
    made = make(client, company)
    resp = client.post(url(company, f"senders/{made['id']}/test"))
    assert resp.status_code == 200, resp.content
    data = resp.json()
    assert data["ok"] is True
    message = OutboundMessage.objects.get(pk=data["messageId"])
    assert message.state == "sent" and message.from_email == "careers@vdtc.co.in"
    assert message.to == ["careers@vdtc.co.in"] and message.sender_id is not None
    sender = SenderAddress.objects.get()
    assert sender.last_test_ok is True and sender.last_tested_at
    # a second Test sends a second message and still succeeds
    assert client.post(url(company, f"senders/{made['id']}/test")).status_code == 200
    assert OutboundMessage.objects.count() == 2
    # passing a Test makes the sender eligible for default
    assert client.post(url(company, f"senders/{made['id']}/default")).status_code == 200


def test_sender_test_failure_stores_detail_and_does_not_keep_retrying(
    api, tech_admin, company, settings, monkeypatch
):
    client = api(tech_admin)
    made = make(client, company)
    client.put(url(company, "smtp"), smtp_body())
    settings.MAIL_TRANSPORT = "smtp"
    settings.DEV_MAIL_REDIRECT_TO = "dev-inbox@example.test"
    fakes.install(monkeypatch, smtp_error=fakes.AUTH_ERROR)
    resp = client.post(url(company, f"senders/{made['id']}/test"))
    problem = assert_problem(resp, 400, "SMTP_TEST_FAILED")
    assert "535" in problem["fieldErrors"]["sender"][0]
    sender = SenderAddress.objects.get()
    assert sender.last_test_ok is False and "535" in sender.last_test_detail
    message = OutboundMessage.objects.get()
    assert message.state == "failed"  # not left queued for the worker to retry
    for text in (resp.content.decode(), sender.last_test_detail, message.error):
        assert SMTP_PASSWORD not in text and "mailer@vdtc.co.in" not in text


def test_sender_test_refused_in_dev_when_real_smtp_has_no_redirect(
    api, tech_admin, company, settings
):
    client = api(tech_admin)
    made = make(client, company)
    settings.MAIL_TRANSPORT = "smtp"
    settings.DEV_MAIL_REDIRECT_TO = ""
    resp = client.post(url(company, f"senders/{made['id']}/test"))
    assert resp.status_code == 400
    assert OutboundMessage.objects.get().error_code == "DEV_REDIRECT_REQUIRED"


def test_inactive_sender_cannot_be_tested(api, tech_admin, company):
    client = api(tech_admin)
    made = make(client, company)
    client.post(url(company, f"senders/{made['id']}/deactivate"))
    assert_problem(
        client.post(url(company, f"senders/{made['id']}/test")), 409, "STATE_NOT_ALLOWED"
    )


# --- the transport and the resolver ---


def send_one(company, sender_id=None, **kw):
    from core.messaging import send_email
    from core.messaging.delivery import deliver

    message = send_email(
        company_id=company.pk, email_type="staff_notification", to=["ravi@candidate.example"],
        context={"title": "Hello", "body": "Body"}, sender_id=sender_id, **kw,
    )  # fmt: skip
    deliver(message.pk)
    message.refresh_from_db()
    return message


@pytest.fixture
def smtp_ready(api, tech_admin, company, settings):
    settings.MAIL_TRANSPORT = "smtp"
    settings.DEV_MAIL_REDIRECT_TO = "dev-inbox@example.test"
    client = api(tech_admin)
    assert client.put(url(company, "smtp"), smtp_body()).status_code == 200
    made = make(client, company, name="VDTC Careers")
    mark_tested(made["id"])
    client.post(url(company, f"senders/{made['id']}/default"))
    return made


def test_smtp_transport_sends_with_reply_to_redirect_and_sent_copy(
    company, smtp_ready, monkeypatch
):
    calls = fakes.install(monkeypatch)
    message = send_one(company)  # no sender_id: the company default
    assert message.state == "sent" and message.from_email == "careers@vdtc.co.in"
    sendmail = next(c for c in calls if c[0] == "sendmail")
    assert sendmail[1] == "careers@vdtc.co.in"
    assert sendmail[2] == ["dev-inbox@example.test"]  # J03: redirected, never the candidate
    raw = sendmail[3].decode()
    assert "Reply-To: careers@vdtc.co.in" in raw  # J07
    assert "X-HRMS-Original-To: ravi@candidate.example" in raw
    append = next(c for c in calls if c[0] == "append")
    assert append[1] == '"Sent"' and append[2] == "(\\Seen)"
    assert append[3] == sendmail[3]  # the Sent copy is exactly what went out
    opened = [c for c in calls if c[0] in ("open_smtp", "open_imap")]
    assert opened[0][1:] == (
        "smtp.example.com",
        587,
        "starttls",
        "mailer@vdtc.co.in",
        SMTP_PASSWORD,
    )
    assert opened[1][1:] == ("imap.example.com", 993, "ssl", "mailer@vdtc.co.in", IMAP_PASSWORD)


def test_imap_failure_is_a_warning_not_a_failed_message(company, smtp_ready, monkeypatch):
    fakes.install(monkeypatch, append_ok=False)
    message = send_one(company)
    assert message.state == "sent"  # SMTP succeeded; the Sent copy failed quietly


def test_sender_login_overrides_the_company_login(
    api, tech_admin, company, smtp_ready, monkeypatch
):
    other = make(
        api(tech_admin),
        company,
        email="hr@vdtc.co.in",
        name="HR",
        loginUsername="hr-box",
        loginPassword=LOGIN_PASSWORD,
    )
    calls = fakes.install(monkeypatch)
    send_one(company, sender_id=other["id"])
    smtp_open = next(c for c in calls if c[0] == "open_smtp")
    assert smtp_open[4:] == ("hr-box", LOGIN_PASSWORD)


def test_transport_failure_is_retried_not_marked_failed_at_once(company, smtp_ready, monkeypatch):
    from core.messaging.delivery import DeliveryRetry

    fakes.install(monkeypatch, smtp_error=fakes.AUTH_ERROR)
    with pytest.raises(DeliveryRetry):
        send_one(company)
    message = OutboundMessage.objects.get()
    assert message.state == "queued" and SMTP_PASSWORD not in message.error


def test_changed_allowed_domains_refuse_an_existing_sender_at_send_time(
    api, tech_admin, company, smtp_ready, monkeypatch
):
    fakes.install(monkeypatch)
    assert send_one(company).state == "sent"
    api(tech_admin).put(url(company, "allowed-domains"), {"domains": ["other.example.org"]})
    message = send_one(company)
    assert message.state == "failed" and message.error_code == "SENDER_DOMAIN_NOT_ALLOWED"


def test_resolver_scopes_to_the_company_and_active_senders(
    api, tech_admin, company, other_company, smtp_ready
):
    mine = SenderAddress.objects.get(from_email="careers@vdtc.co.in")
    assert registrations.resolve_sender(company.pk, mine.pk).from_email == "careers@vdtc.co.in"
    assert registrations.resolve_sender(other_company.pk, mine.pk) is None  # another company's id
    assert registrations.resolve_sender(other_company.pk, None) is None
    assert registrations.resolve_sender(company.pk, None).sender_id == mine.pk  # default
    SenderAddress.objects.filter(pk=mine.pk).update(status="inactive", is_default=False)
    assert registrations.resolve_sender(company.pk, mine.pk) is None
    assert registrations.resolve_sender(company.pk, None) is None


def test_credentials_repr_hides_secrets(company, smtp_ready):
    mine = SenderAddress.objects.get(from_email="careers@vdtc.co.in")
    creds = registrations.resolve_sender(company.pk, mine.pk)
    assert SMTP_PASSWORD not in repr(creds) and SMTP_PASSWORD not in str(creds)


# --- permissions ---

ENDPOINTS = [
    ("get", "senders", None),
    ("post", "senders", {"fromName": "Perm", "fromEmail": "perm@vdtc.co.in"}),
]


@pytest.mark.parametrize(("method", "tail", "body"), ENDPOINTS)
def test_permission_matrix(
    method, tail, body, tech_admin, hr_admin, recruiter, hiring_manager, panel_user, company
):
    assert_permission_matrix(
        url(company, tail), method, allowed=[tech_admin],
        denied=[hr_admin, recruiter, hiring_manager, panel_user],
        data_factory=(lambda u: {**body, "fromEmail": f"p{abs(hash(u.email))}@vdtc.co.in"}) if body else None,
    )  # fmt: skip


@pytest.mark.parametrize("action", ["test", "default", "deactivate", "activate"])
def test_sender_actions_permission_matrix(
    action, tech_admin, hr_admin, recruiter, hiring_manager, panel_user, company
):
    sender = SenderAddress.objects.create(company=company, from_name="P", from_email="p@vdtc.co.in")
    assert_permission_matrix(
        url(company, f"senders/{sender.id}/{action}"), "post", allowed=[tech_admin],
        denied=[hr_admin, recruiter, hiring_manager, panel_user],
    )  # fmt: skip


def test_detail_and_patch_permissions(
    tech_admin, hr_admin, recruiter, hiring_manager, panel_user, company
):
    sender = SenderAddress.objects.create(company=company, from_name="P", from_email="p@vdtc.co.in")
    for method, data in (("get", None), ("patch", {"fromName": "Q"})):
        assert_permission_matrix(
            url(company, f"senders/{sender.id}"), method, allowed=[tech_admin],
            denied=[hr_admin, recruiter, hiring_manager, panel_user],
            data_factory=(lambda u, d=data: d) if data else None,
        )  # fmt: skip


def test_options_open_to_every_member_but_not_to_outsiders(
    api, hr_admin, recruiter, hiring_manager, panel_user, outsider, company
):
    SenderAddress.objects.create(company=company, from_name="P", from_email="p@vdtc.co.in")
    for user in (hr_admin, recruiter, hiring_manager, panel_user):
        resp = api(user).get(url(company, "senders/options"))
        assert resp.status_code == 200 and resp.json()["results"][0]["fromEmail"] == "p@vdtc.co.in"
        assert set(resp.json()["results"][0]) == {
            "id",
            "fromName",
            "fromEmail",
            "isDefault",
            "lastTestOk",
        }
    assert_other_company_denied(api(outsider), "get", url(company, "senders/options"))


def test_anonymous_is_401(anon_api, company):
    assert anon_api.get(url(company, "senders/options")).status_code == 401
    assert anon_api.get(url(company)).status_code == 401


def test_other_company_denied_on_every_sender_endpoint(api, outsider, company, other_company):
    sender = SenderAddress.objects.create(company=company, from_name="P", from_email="p@vdtc.co.in")
    client = api(outsider)
    body = {"fromName": "X", "fromEmail": "x@vdtc.co.in"}
    assert_other_company_denied(client, "get", url(company))
    assert_other_company_denied(client, "post", url(company), body)
    assert_other_company_denied(client, "get", url(company, f"senders/{sender.id}"))
    assert_other_company_denied(
        client, "patch", url(company, f"senders/{sender.id}"), {"fromName": "Q"}
    )
    for action in ("test", "default", "deactivate", "activate"):
        assert_other_company_denied(client, "post", url(company, f"senders/{sender.id}/{action}"))


def test_a_sender_id_of_another_company_is_not_found(api, tech_admin, company, other_company):
    foreign = SenderAddress.objects.create(
        company=other_company, from_name="F", from_email="f@vite.co.in"
    )
    client = api(tech_admin)
    assert_problem(client.get(url(company, f"senders/{foreign.id}")), 404, "NOT_FOUND")
    assert_problem(
        client.patch(url(company, f"senders/{foreign.id}"), {"fromName": "Z"}), 404, "NOT_FOUND"
    )
    for action in ("test", "default", "deactivate", "activate"):
        assert_problem(
            client.post(url(company, f"senders/{foreign.id}/{action}")), 404, "NOT_FOUND"
        )
    foreign.refresh_from_db()
    assert foreign.from_name == "F"
