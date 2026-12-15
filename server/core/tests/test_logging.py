import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import structlog

from core import logging as hlog
from core.clientip import client_ip

SERVER_DIR = Path(__file__).resolve().parents[2]


def test_redact_keys_contract():
    assert {
        "password", "token", "otp", "secret", "salary", "authorization", "cookie", "refresh",
        "pan", "aadhaar", "account_number",
    } <= set(hlog.REDACT_KEYS)  # fmt: skip


@pytest.mark.parametrize(
    "key", ["password", "newPassword", "access_token", "refreshToken", "Authorization", "otp",
            "pan", "aadhaar", "account_number", "accountNumber", "salary", "client_secret"],
)  # fmt: skip
def test_sensitive_keys_are_redacted(key):
    assert hlog.is_redacted_key(key)


@pytest.mark.parametrize("key", ["company", "panel", "company_id", "span", "name", "email", "ip"])
def test_innocent_keys_are_not_redacted(key):
    assert not hlog.is_redacted_key(key)


def test_redact_nested_structures():
    out = hlog.redact({"a": {"password": "x", "items": [{"token": "t", "ok": 1}]}, "b": 2})
    assert out == {
        "a": {"password": "[redacted]", "items": [{"token": "[redacted]", "ok": 1}]},
        "b": 2,
    }


def test_logger_redacts_event_fields():
    from structlog.testing import capture_logs

    log = structlog.get_logger("t")
    # The redact processor is part of the real chain; run it directly like structlog would.
    event = hlog._redact_processor(None, "info", {"event": "x", "password": "p", "n": 1})
    assert event["password"] == "[redacted]" and event["n"] == 1
    with capture_logs() as logs:
        log.info("x", n=1)
    assert logs


def test_real_json_pipeline_redacts(capsys, tmp_path, settings):
    settings.LOG_FORMAT = "json"
    settings.LOG_FILE_DIR = ""
    hlog.configure_logging(force=True)
    try:
        structlog.get_logger("t").info("auth.login", password="hunter2", user_id="u1")
        logging.getLogger("django.test").warning("plain %s", "message")
        out = capsys.readouterr().out.strip().splitlines()
    finally:
        settings.LOG_FORMAT = "console"
        hlog.configure_logging(force=True)
    assert "hunter2" not in "".join(out)
    first = json.loads(out[0])
    assert first["event"] == "auth.login" and first["password"] == "[redacted]"
    assert first["service"] == "hrms-api" and first["env"] == "test" and "timestamp" in first


def test_path_tokens_are_replaced():
    token = "Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA_-"
    assert hlog.sanitize_path(f"/api/v1/public/applications/{token}") == (
        "/api/v1/public/applications/<token>"
    )
    uid = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"
    assert hlog.sanitize_path(f"/api/v1/c/vdtc/jobs/{uid}") == f"/api/v1/c/vdtc/jobs/{uid}"


def test_dated_file_handler_writes_and_prunes(tmp_path):
    old_day = (datetime.now() - timedelta(days=45)).strftime("%Y-%m-%d")
    recent = (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")
    (tmp_path / f"api-{old_day}.jsonl").write_text("{}")
    (tmp_path / f"api-{recent}.jsonl").write_text("{}")
    (tmp_path / f"worker-{old_day}.jsonl").write_text("{}")  # other process: left alone
    (tmp_path / "notes.txt").write_text("keep")
    handler = hlog.DatedFileHandler(tmp_path, "api", retention_days=30)
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.emit(logging.LogRecord("x", logging.INFO, "f", 1, "hello", None, None))
    handler.close()
    names = {p.name for p in tmp_path.iterdir()}
    assert f"api-{old_day}.jsonl" not in names
    assert f"api-{recent}.jsonl" in names
    assert f"worker-{old_day}.jsonl" in names and "notes.txt" in names
    today = [n for n in names if n.startswith("api-") and n not in {f"api-{recent}.jsonl"}]
    assert len(today) == 1
    assert (tmp_path / today[0]).read_text().strip() == "hello"


@pytest.mark.parametrize(
    ("argv", "name"),
    [
        (["celery", "-A", "config", "worker"], "worker"),
        (["celery", "-A", "config", "beat"], "beat"),
        (["manage.py", "runserver"], "api"),
        (["manage.py", "migrate"], "manage"),
    ],
)
def test_process_names(argv, name, monkeypatch):
    monkeypatch.delenv("HRMS_PROCESS", raising=False)
    assert hlog.detect_process_name(argv) == name


def _request(remote, xff=None):
    from django.test import RequestFactory

    extra = {"REMOTE_ADDR": remote}
    if xff:
        extra["HTTP_X_FORWARDED_FOR"] = xff
    return RequestFactory().get("/", **extra)


def test_client_ip_ignores_forwarded_header_without_trusted_proxy(settings):
    settings.TRUSTED_PROXY_COUNT = 0
    assert client_ip(_request("10.0.0.9", "1.2.3.4")) == "10.0.0.9"


def test_client_ip_takes_nth_from_right_with_trusted_proxy(settings):
    settings.TRUSTED_PROXY_COUNT = 1
    # a client-forged left entry is ignored: nginx appended the real peer on the right
    assert client_ip(_request("10.0.0.9", "6.6.6.6, 203.0.113.7")) == "203.0.113.7"
    settings.TRUSTED_PROXY_COUNT = 2
    assert client_ip(_request("10.0.0.9", "6.6.6.6, 203.0.113.7, 10.1.1.1")) == "203.0.113.7"
    assert client_ip(_request("10.0.0.9", "not-an-ip")) == "10.0.0.9"


# --- production settings guard (run in a subprocess so settings import is clean) ---

_PROD_ENV = {
    "HRMS_ENV_FILE": str(SERVER_DIR / "does-not-exist.env"),
    "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    "DJANGO_SECRET_KEY": "x" * 50,
    "DB_NAME": "hrms",
    "DB_PASSWORD": "pw",
    "ALLOWED_HOSTS": "hrms.vdtc.co.in",
    "CORS_ALLOWED_ORIGINS": "https://hrms.vdtc.co.in",
    "PUBLIC_URL": "https://hrms.vdtc.co.in",
    "JWT_SIGNING_KEY": "j" * 40,
    "HMAC_KEY": "aGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGg=",  # base64 of 32 bytes
    "TRUSTED_PROXY_COUNT": "1",
    "ENCRYPTION_KEYS": "k" * 44,
    "MAIL_TRANSPORT": "smtp",
}


def _load_prod(**overrides):
    # The parent process may have loaded a developer .env; dev-only keys must not leak into the
    # prod check (prod refuses them, which is what test_prod_refuses_unsafe_configuration covers).
    dev_only = {"ENVIRONMENT", "DEV_MAIL_REDIRECT_TO", "DEV_EXTRA_SENDER_DOMAINS"}
    env = {k: v for k, v in os.environ.items() if k not in _PROD_ENV and k not in dev_only}
    env.update(_PROD_ENV)
    for key, value in overrides.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    code = (
        "import django, json; from django.conf import settings; "
        "print(json.dumps({k: getattr(settings, k) for k in ['SESSION_COOKIE_SECURE',"
        "'CSRF_COOKIE_SECURE','SECURE_SSL_REDIRECT','SECURE_HSTS_SECONDS','X_FRAME_OPTIONS',"
        "'DEBUG','IS_PROD','SECURE_HSTS_INCLUDE_SUBDOMAINS','SECURE_REFERRER_POLICY',"
        "'AUTH_COOKIE_SECURE']}))"
    )
    return subprocess.run(
        [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, r'{SERVER_DIR}'); {code}"],
        env=env, capture_output=True, text=True, cwd=SERVER_DIR, timeout=60,
    )  # fmt: skip


def test_prod_settings_are_hardened():
    done = _load_prod()
    assert done.returncode == 0, done.stderr[-500:]
    values = json.loads(done.stdout)
    assert values["SESSION_COOKIE_SECURE"] and values["CSRF_COOKIE_SECURE"]
    assert values["SECURE_SSL_REDIRECT"] and values["SECURE_HSTS_SECONDS"] >= 31536000
    assert values["SECURE_HSTS_INCLUDE_SUBDOMAINS"] and values["X_FRAME_OPTIONS"] == "DENY"
    assert values["DEBUG"] is False and values["IS_PROD"] is True
    assert values["AUTH_COOKIE_SECURE"] is True
    assert values["SECURE_REFERRER_POLICY"] == "same-origin"


@pytest.mark.parametrize(
    "overrides",
    [
        {"ALLOWED_HOSTS": None},
        {"ALLOWED_HOSTS": "*"},
        {"CORS_ALLOWED_ORIGINS": None},
        {"CORS_ALLOWED_ORIGINS": "*"},
        {"PUBLIC_URL": "http://hrms.vdtc.co.in"},
        {"JWT_SIGNING_KEY": None},
        {"JWT_SIGNING_KEY": "short-key"},
        {"HMAC_KEY": None},
        {"HMAC_KEY": "c2hvcnQ="},  # base64 of 5 bytes
        {"HMAC_KEY": "not base64 !!!"},
        {"TRUSTED_PROXY_COUNT": None},
        {"TRUSTED_PROXY_COUNT": "0"},
        {"MAIL_TRANSPORT": "file"},
        {"DEV_MAIL_REDIRECT_TO": "dev@example.com"},
        {"DEV_EXTRA_SENDER_DOMAINS": "example.com"},
    ],
)
def test_prod_refuses_unsafe_configuration(overrides):
    done = _load_prod(**overrides)
    assert done.returncode != 0
    assert "ImproperlyConfigured" in done.stderr


def test_dev_secure_flags_are_off_in_test_settings(settings):
    assert not getattr(settings, "SESSION_COOKIE_SECURE", False)
    assert not getattr(settings, "SECURE_SSL_REDIRECT", False)
    assert settings.AUTH_COOKIE_SECURE is False


def test_camel_case_parser_keeps_verbatim_fields():
    """Keys inside ignore_fields reach the server exactly as sent; everything else is snake_cased."""
    from io import BytesIO

    from djangorestframework_camel_case.parser import CamelCaseJSONParser

    body = {
        "displayName": "VDTC",
        "brandTokens": {"headingFont": "Cormorant Garamond", "primaryColor": "#1B2A4A"},
        "schema": {"sections": [{"questionId": "q1", "helpText": "x"}]},
        "answers": {"q1": {"otherText": "y"}},
    }
    parsed = CamelCaseJSONParser().parse(BytesIO(json.dumps(body).encode()))
    assert parsed["display_name"] == "VDTC"
    assert parsed["brand_tokens"] == body["brandTokens"]
    assert parsed["schema"] == body["schema"]
    assert parsed["answers"] == body["answers"]


def test_camel_case_settings_contract(settings):
    assert settings.JSON_UNDERSCOREIZE["no_underscore_before_number"] is True
    assert {"schema", "draftSchema", "answers", "snapshot", "brandTokens", "payload", "context",
            "params", "value"} == set(settings.JSON_UNDERSCOREIZE["ignore_fields"])  # fmt: skip
    assert settings.JSON_CAMEL_CASE["JSON_UNDERSCOREIZE"] is settings.JSON_UNDERSCOREIZE
    assert settings.USE_TZ and settings.TIME_ZONE == "Asia/Kolkata"
    assert settings.CELERY_TIMEZONE == "Asia/Kolkata"
    assert settings.DEFAULT_AUTO_FIELD == "django.db.models.AutoField"
    from django.apps import apps

    for label in ("core", "accounts", "companies", "masters", "notifications"):
        assert apps.get_app_config(label).default_auto_field == "django.db.models.BigAutoField"


# --- search text is never logged or stored (AS-42) ---------------------------------------------


def test_search_is_a_redacted_key():
    assert hlog.is_redacted_key("search") and hlog.is_redacted_key("q")
    assert not hlog.is_redacted_key("query_keys") and not hlog.is_redacted_key("quota")
    assert hlog.redact({"filters": {"search": "9876543210", "status": "active"}}) == {
        "filters": {"search": "[redacted]", "status": "active"}
    }


def test_access_log_never_contains_query_values(client):
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        client.get("/api/v1/c/vdtc/nothing?search=ravi%40gmail.com&q=9876543210&status=open")
    line = next(r for r in logs if r["event"] == "http.request")
    assert line["query_keys"] == ["q", "search", "status"] and "9876543210" not in repr(logs)
    assert "ravi" not in repr(logs) and "gmail" not in repr(logs)


def test_real_log_output_has_no_search_text(capsys, settings):
    settings.LOG_FORMAT = "json"
    settings.LOG_FILE_DIR = ""
    hlog.configure_logging(force=True)
    try:
        client = __import__("django.test", fromlist=["Client"]).Client()
        client.get("/api/v1/c/vdtc/nothing?search=9876543210")
        structlog.get_logger("t").info("export.requested", search="9876543210")
        out = capsys.readouterr().out
    finally:
        settings.LOG_FORMAT = "console"
        hlog.configure_logging(force=True)
    assert "9876543210" not in out and "http.request" in out


@pytest.mark.django_db
def test_event_payload_never_stores_search_text(company):
    from core.events import record_event
    from core.models import Event

    record_event(
        event_type="export.downloaded",
        company=company,
        payload={
            "screen": "Applicants",
            "filters": {"search": "ravi@gmail.com", "stage": "applied"},
        },
    )
    stored = Event.objects.get(event_type="export.downloaded").payload
    assert stored["filters"] == {"search": "[redacted]", "stage": "applied"}
    assert "ravi" not in str(stored)


@pytest.mark.django_db
def test_safety_net_event_path_has_no_query(api, hr_admin, company):
    from core.models import Event

    api(hr_admin).post(f"/api/v1/c/{company.slug}/nothing?search=ravi%40gmail.com", {})
    for event in Event.objects.filter(event_type="api.mutation"):
        assert "ravi" not in str(event.payload) and "?" not in event.payload["path"]
