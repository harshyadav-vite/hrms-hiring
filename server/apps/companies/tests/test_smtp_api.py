import json

import pytest
from django.db import connection

from apps.companies.models import SmtpConfig
from apps.companies.tests import fakes
from apps.companies.tests.fakes import IMAP_PASSWORD, SMTP_PASSWORD
from core.models import Event
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def url(company, tail="smtp"):
    return f"/api/v1/c/{company.slug}/{tail}"


def body(**over):
    data = {
        "smtp": {
            "host": "smtp.example.com", "port": 587, "security": "starttls",
            "username": "mailer@vdtc.co.in", "password": SMTP_PASSWORD,
        },
        "imap": {
            "host": "imap.example.com", "port": 993, "security": "ssl",
            "sentFolder": "Sent", "username": "mailer@vdtc.co.in", "password": IMAP_PASSWORD,
        },
    }  # fmt: skip
    data.update(over)
    return data


def no_secrets(text):
    assert SMTP_PASSWORD not in text and IMAP_PASSWORD not in text


def test_get_before_configuration(api, tech_admin, company):
    resp = api(tech_admin).get(url(company))
    assert resp.status_code == 200 and resp.json()["configured"] is False


def test_put_stores_encrypted_and_never_returns_secrets(api, tech_admin, company):
    client = api(tech_admin)
    put = client.put(url(company), body())
    assert put.status_code == 200, put.content
    got = client.get(url(company))
    for resp in (put, got):
        no_secrets(resp.content.decode())
        data = resp.json()
        assert data["smtp"]["passwordSet"] is True and data["imap"]["passwordSet"] is True
        assert "password" not in data["smtp"] and "password" not in data["imap"]
    # encrypted at rest: the raw column holds neither password
    with connection.cursor() as cursor:
        cursor.execute("select smtp_password, imap_password from companies_smtpconfig")
        raw = cursor.fetchone()
    assert all(
        SMTP_PASSWORD.encode() not in bytes(col) and IMAP_PASSWORD.encode() not in bytes(col)
        for col in raw
    )
    assert SmtpConfig.objects.get().smtp_password == SMTP_PASSWORD  # and it decrypts


def test_idempotent_replay_does_not_return_secrets(api, tech_admin, company):
    client = api(tech_admin)
    first = client.put(url(company), body(), HTTP_IDEMPOTENCY_KEY="smtp-key-0001")
    replay = client.put(url(company), body(), HTTP_IDEMPOTENCY_KEY="smtp-key-0001")
    assert first.status_code == 200 and replay.status_code == 200
    assert replay["Idempotent-Replay"] == "true"
    no_secrets(first.content.decode() + replay.content.decode())
    from core.models import IdempotencyRecord

    for record in IdempotencyRecord.objects.all():
        no_secrets(json.dumps(record.response_body, default=str))


def test_omitted_or_blank_secret_keeps_the_stored_one(api, tech_admin, company):
    client = api(tech_admin)
    client.put(url(company), body())
    data = body()
    del data["smtp"]["password"]
    data["imap"]["password"] = ""
    data["smtp"]["host"] = "smtp2.example.com"
    assert client.put(url(company), data).status_code == 200
    config = SmtpConfig.objects.get()
    assert config.smtp_host == "smtp2.example.com"
    assert config.smtp_password == SMTP_PASSWORD and config.imap_password == IMAP_PASSWORD


def test_replacing_a_secret_and_event_lists_names_only(api, tech_admin, company):
    client = api(tech_admin)
    client.put(url(company), body())
    new = body()
    new["smtp"]["password"] = "Brand-New-Pw-789"
    new["smtp"]["port"] = 465
    new["smtp"]["security"] = "ssl"
    assert client.put(url(company), new).status_code == 200
    events = list(Event.objects.filter(event_type="companies.smtp.updated").order_by("occurred_at"))
    assert len(events) == 2
    assert events[1].payload == {"changed_fields": ["smtp_password", "smtp_port", "smtp_security"]}
    text = json.dumps([e.payload for e in events])
    no_secrets(text)
    assert "Brand-New-Pw-789" not in text and "smtp.example.com" not in text


def test_same_settings_twice_is_a_no_op(api, tech_admin, company):
    client = api(tech_admin)
    client.put(url(company), body())
    client.put(url(company), body())  # runs twice
    assert SmtpConfig.objects.count() == 1
    assert Event.objects.filter(event_type="companies.smtp.updated").count() == 1


def test_validation(api, tech_admin, company):
    client = api(tech_admin)
    cases = [
        ({"smtp": {"port": 22}}, "smtp.port"),
        ({"smtp": {"host": "http://evil.example.com"}}, "smtp.host"),
        ({"imap": {"port": 587}}, "imap.port"),
        ({"imap": {"sentFolder": 'Sent" LOGOUT'}}, "imap.sentFolder"),
        ({"smtp": {"username": "a\r\nb"}}, "smtp.username"),
    ]
    for patch, field in cases:
        data = body()
        for block, values in patch.items():
            data[block].update(values)
        resp = client.put(url(company), data)
        assert resp.status_code == 400, (patch, resp.content)
        assert field in resp.json()["fieldErrors"], (field, resp.json())
    assert SmtpConfig.objects.count() == 0


def test_first_save_needs_the_password_for_a_login(api, tech_admin, company):
    data = body()
    del data["smtp"]["password"]
    resp = api(tech_admin).put(url(company), data)
    assert resp.status_code == 400 and "smtp.password" in resp.json()["fieldErrors"]


def test_prod_refuses_private_literal_host(api, tech_admin, company, settings):
    settings.IS_PROD = True
    data = body()
    data["smtp"]["host"] = "169.254.169.254"
    resp = api(tech_admin).put(url(company), data)
    assert resp.status_code == 400 and "smtp.host" in resp.json()["fieldErrors"]


def test_test_without_config(api, tech_admin, company):
    assert_problem(api(tech_admin).post(url(company, "smtp/test")), 400, "SMTP_NOT_CONFIGURED")


def test_test_success_is_stored(api, tech_admin, company, monkeypatch):
    client = api(tech_admin)
    client.put(url(company), body())
    calls = fakes.install(monkeypatch)
    resp = client.post(url(company, "smtp/test"))
    assert resp.status_code == 200, resp.content
    data = resp.json()
    assert data["ok"] is True and data["smtp"]["ok"] and data["imap"]["ok"]
    no_secrets(resp.content.decode())
    kinds = [c[0] for c in calls]
    assert kinds[:3] == ["open_smtp", "noop", "quit"] and "select" in kinds and "logout" in kinds
    select = next(c for c in calls if c[0] == "select")
    assert select[1] == '"Sent"' and select[2] is True  # read-only
    got = client.get(url(company)).json()
    assert got["lastTest"]["ok"] is True and got["lastTest"]["testedAt"]
    no_secrets(client.get(url(company)).content.decode())


def test_test_failure_stores_detail_without_credentials(api, tech_admin, company, monkeypatch):
    client = api(tech_admin)
    client.put(url(company), body())
    fakes.install(monkeypatch, smtp_error=fakes.AUTH_ERROR, imap_error=fakes.IMAP_ERROR)
    resp = client.post(url(company, "smtp/test"))
    problem = assert_problem(resp, 400, "SMTP_TEST_FAILED")
    assert set(problem["fieldErrors"]) == {"smtp", "imap"}
    assert "535" in problem["fieldErrors"]["smtp"][0]
    config = SmtpConfig.objects.get()
    assert config.last_test_ok is False and "535" in config.last_test_detail
    for text in (
        resp.content.decode(),
        config.last_test_detail,
        json.dumps(config.last_test_parts),
    ):
        no_secrets(text)
        assert "mailer@vdtc.co.in" not in text and "bad credentials" not in text
    events = Event.objects.filter(event_type="companies.smtp.tested")
    assert events.count() == 1 and events[0].payload["ok"] is False
    no_secrets(json.dumps(events[0].payload))


def test_test_failure_logs_no_secret(api, tech_admin, company, monkeypatch, caplog):
    client = api(tech_admin)
    client.put(url(company), body())
    fakes.install(monkeypatch, smtp_error=fakes.AUTH_ERROR)
    caplog.set_level("DEBUG")
    client.post(url(company, "smtp/test"))
    no_secrets(caplog.text)


def test_imap_only_failure_marks_the_test_failed(api, tech_admin, company, monkeypatch):
    client = api(tech_admin)
    client.put(url(company), body())
    fakes.install(monkeypatch, select_ok=False)
    problem = assert_problem(client.post(url(company, "smtp/test")), 400, "SMTP_TEST_FAILED")
    assert set(problem["fieldErrors"]) == {"imap"}


def test_editing_a_connection_field_clears_the_last_test(api, tech_admin, company, monkeypatch):
    client = api(tech_admin)
    client.put(url(company), body())
    fakes.install(monkeypatch)
    client.post(url(company, "smtp/test"))
    data = body()
    data["smtp"]["host"] = "other.example.com"
    client.put(url(company), data)
    assert client.get(url(company)).json()["lastTest"] is None
    assert SmtpConfig.objects.get().last_test_ok is None


def test_blank_imap_login_reuses_the_smtp_login(api, tech_admin, company, monkeypatch):
    client = api(tech_admin)
    data = body()
    data["imap"]["username"] = ""
    del data["imap"]["password"]
    assert client.put(url(company), data).status_code == 200
    calls = fakes.install(monkeypatch)
    client.post(url(company, "smtp/test"))
    imap_open = next(c for c in calls if c[0] == "open_imap")
    assert imap_open[4:] == ("mailer@vdtc.co.in", SMTP_PASSWORD)


def test_test_endpoint_is_throttled(api, tech_admin, company, monkeypatch):
    client = api(tech_admin)
    client.put(url(company), body())
    fakes.install(monkeypatch)
    codes = [client.post(url(company, "smtp/test")).status_code for _ in range(8)]
    assert codes[:6] == [200] * 6 and 429 in codes[6:]


@pytest.mark.parametrize(
    ("method", "tail"), [("get", "smtp"), ("put", "smtp"), ("post", "smtp/test")]
)
def test_permission_matrix(
    method, tail, tech_admin, hr_admin, recruiter, hiring_manager, panel_user, company, monkeypatch
):
    fakes.install(monkeypatch)
    assert_permission_matrix(
        url(company, tail), method, allowed=[tech_admin],
        denied=[hr_admin, recruiter, hiring_manager, panel_user],
        data_factory=(lambda u: body()) if method == "put" else None,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("method", "tail"), [("get", "smtp"), ("put", "smtp"), ("post", "smtp/test")]
)
def test_other_company_denied(method, tail, api, outsider, company):
    assert_other_company_denied(
        api(outsider), method, url(company, tail), body() if method == "put" else None
    )


def _no_socket(monkeypatch):
    """Any attempt to open a real SMTP/IMAP connection fails the test."""
    from apps.companies.integrations import imap, smtp

    def refuse(**_kw):
        raise AssertionError("a socket was opened in a local mail transport mode")

    monkeypatch.setattr(smtp, "open_smtp", refuse)
    monkeypatch.setattr(imap, "open_imap", refuse)


def test_u33_03_file_transport_test_writes_the_outbox_file_and_opens_no_socket(
    api, tech_admin, company, monkeypatch, settings, tmp_path
):
    """BUG-U33-03: with MAIL_TRANSPORT=file the saved (dummy) host is never contacted."""
    settings.MAIL_TRANSPORT = "file"
    settings.MAIL_FILE_DIR = str(tmp_path)
    client = api(tech_admin)
    client.put(url(company), body())
    _no_socket(monkeypatch)
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        resp = client.post(url(company, "smtp/test"))
    warned = [r for r in logs if r["event"] == "companies.smtp.test_local_transport"]
    assert warned and warned[0]["log_level"] == "warning" and warned[0]["transport"] == "file"
    assert resp.status_code == 200, resp.content
    data = resp.json()
    assert data["ok"] is True and data["smtp"]["ok"] and data["imap"]["ok"]
    assert "written to the outbox file" in data["smtp"]["detail"]
    assert "No mail server was contacted" in data["smtp"]["detail"]
    assert "Not contacted" in data["imap"]["detail"]
    assert len(list(tmp_path.glob("*.eml"))) == 1
    no_secrets(resp.content.decode())
    config = SmtpConfig.objects.get()
    assert config.last_test_ok is True and "outbox file" in config.last_test_detail
    assert Event.objects.filter(event_type="companies.smtp.tested", payload__ok=True).count() == 1


def test_u33_03_file_transport_failure_is_a_readable_failed_test(
    api, tech_admin, company, monkeypatch, settings, tmp_path
):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x")
    settings.MAIL_TRANSPORT = "file"
    settings.MAIL_FILE_DIR = str(blocker / "outbox")  # cannot be created under a file
    client = api(tech_admin)
    client.put(url(company), body())
    _no_socket(monkeypatch)
    problem = assert_problem(client.post(url(company, "smtp/test")), 400, "SMTP_TEST_FAILED")
    assert set(problem["fieldErrors"]) == {"smtp"}
    assert str(tmp_path) not in json.dumps(problem)  # no server path in the answer


def test_u33_03_console_transport_test_prints_the_message(
    api, tech_admin, company, monkeypatch, settings, capsys
):
    settings.MAIL_TRANSPORT = "console"
    client = api(tech_admin)
    client.put(url(company), body())
    _no_socket(monkeypatch)
    resp = client.post(url(company, "smtp/test"))
    assert resp.status_code == 200 and resp.json()["ok"] is True
    assert "server console" in resp.json()["smtp"]["detail"]
    assert "No mail server was contacted" in resp.json()["smtp"]["detail"]
    assert "Mail server test" in capsys.readouterr().out


def test_u33_03_real_smtp_mode_still_connects_to_the_saved_host(
    api, tech_admin, company, monkeypatch, settings
):
    settings.MAIL_TRANSPORT = "smtp"
    client = api(tech_admin)
    client.put(url(company), body())
    calls = fakes.install(monkeypatch)
    resp = client.post(url(company, "smtp/test"))
    assert resp.status_code == 200
    assert [c[0] for c in calls][:3] == ["open_smtp", "noop", "quit"] and "select" in [
        c[0] for c in calls
    ]
    assert "Connected, logged in" in resp.json()["smtp"]["detail"]

