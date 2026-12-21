import datetime as dt
import hashlib
import hmac
import json
import time

import pytest
import structlog.testing

from apps.messaging.models import WebhookReceipt, WhatsAppConfig, WhatsAppTemplate
from apps.messaging.whatsapp import expected_signature, get_provider, verify_signature
from core.messaging import DisabledWhatsAppProvider
from core.models import Event, OutboundMessage
from core.testing.asserts import (
    assert_no_internal_fields,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

TOKEN = "wa-access-token-SECRET-111"  # noqa: S105 - test-only values
SECRET = "wa-webhook-secret-SECRET-222"  # noqa: S105
URL = "/api/v1/c/vdtc/whatsapp"
HOOK = "/api/v1/public/webhooks/whatsapp/acmewa"


_clock = {"offset": 0}


def now_ts(shift: int = 0) -> str:
    """A fresh unix timestamp each call, so two requests never share a signature by accident."""
    _clock["offset"] += 1
    return str(int(time.time()) + shift + _clock["offset"] % 5)


def sign(body: bytes, secret=SECRET, ts: str | None = None) -> str:
    ts = ts or now_ts()
    return (
        "sha256=" + hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    )


@pytest.fixture
def configured(company, tech_admin, api):
    resp = api(tech_admin).put(
        URL,
        {
            "providerName": "acmewa",
            "apiBaseUrl": "https://api.acmewa.example/v1",
            "senderNumber": "+919876543210",
            "accessToken": TOKEN,
            "webhookSecret": SECRET,
            "templates": [
                {
                    "emailType": "interview_invitation",
                    "providerTemplate": "interview_invite_v1",
                    "params": ["candidate_name", "date_long"],
                },
            ],
        },
        format="json",
    )
    assert resp.status_code == 200, resp.content
    return resp


# --- settings --------------------------------------------------------------------------------


def test_whatsapp_manage_is_technical_admin_only(
    company, tech_admin, hr_admin, recruiter, hiring_manager, panel_user, outsider
):
    others = [hr_admin, recruiter, hiring_manager, panel_user, outsider]
    assert_permission_matrix(URL, "get", allowed=[tech_admin], denied=others)
    assert_permission_matrix(
        URL, "put", allowed=[tech_admin], denied=others, data_factory=lambda u: {}
    )


def test_other_company_is_denied(company, outsider, api):
    assert_other_company_denied(api(outsider), "get", URL)
    assert_other_company_denied(api(outsider), "put", URL, {})


def test_empty_settings_screen_data(company, tech_admin, api):
    body = api(tech_admin).get(URL).json()
    assert body["active"] is False and body["lockedReason"] == "No provider connected"
    assert body["accessTokenSet"] is False and body["webhookSecretSet"] is False
    assert len(body["templates"]) == 10 and body["templates"][0]["providerTemplate"] == ""


def test_activating_is_refused(company, tech_admin, api):
    resp = api(tech_admin).put(URL, {"active": True, "providerName": "acmewa"}, format="json")
    body = assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert "No provider connected" in body["detail"]
    assert not WhatsAppConfig.objects.filter(company=company).exists()  # nothing was saved


def test_active_can_never_be_true_in_the_database(company):
    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError), transaction.atomic():
        WhatsAppConfig.objects.create(company=company, active=True)


def test_secrets_are_write_only_and_never_returned_or_logged(configured, company, tech_admin, api):
    config = WhatsAppConfig.objects.get(company=company)
    assert config.access_token == TOKEN and config.webhook_secret == SECRET  # decrypted in Python
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("select access_token, webhook_secret from messaging_whatsappconfig")
        stored_token, stored_secret = cursor.fetchone()
    assert TOKEN.encode() not in bytes(stored_token)  # encrypted at rest
    assert SECRET.encode() not in bytes(stored_secret)
    for resp in (configured, api(tech_admin).get(URL)):
        text = resp.content.decode()
        assert TOKEN not in text and SECRET not in text
        body = resp.json()
        assert body["accessTokenSet"] is True and body["webhookSecretSet"] is True
        assert "accessToken" not in body and "webhookSecret" not in body
    events = repr(
        list(Event.objects.filter(event_type="messaging.whatsapp.saved").values("payload"))
    )
    assert TOKEN not in events and SECRET not in events


def test_a_blank_secret_keeps_the_stored_one_and_a_new_one_replaces_it(
    configured, company, tech_admin, api
):
    api(tech_admin).put(URL, {"providerName": "acmewa", "accessToken": ""}, format="json")
    assert WhatsAppConfig.objects.get(company=company).access_token == TOKEN
    api(tech_admin).put(
        URL, {"providerName": "acmewa", "accessToken": "new-token-value"}, format="json"
    )
    assert WhatsAppConfig.objects.get(company=company).access_token == "new-token-value"
    assert WhatsAppConfig.objects.get(company=company).webhook_secret == SECRET


def test_save_runs_twice_with_the_same_key_stores_once(company, tech_admin, api):
    key = "u17-wa-save-123456"
    body = {"providerName": "acmewa", "accessToken": TOKEN}
    first = api(tech_admin).put(URL, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    second = api(tech_admin).put(URL, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert second["Idempotent-Replay"] == "true" and first.json() == second.json()
    assert TOKEN not in second.content.decode()
    assert WhatsAppConfig.objects.filter(company=company).count() == 1
    assert Event.objects.filter(event_type="messaging.whatsapp.saved").count() == 1


def test_template_map_is_saved_and_replaced(configured, company, tech_admin, api):
    row = WhatsAppTemplate.objects.get(company=company)
    assert (row.email_type, row.provider_template, row.params) == (
        "interview_invitation",
        "interview_invite_v1",
        ["candidate_name", "date_long"],
    )
    mapped = {t["emailType"]: t for t in api(tech_admin).get(URL).json()["templates"]}
    assert mapped["interview_invitation"]["params"] == ["candidate_name", "date_long"]
    api(tech_admin).put(
        URL,
        {
            "templates": [
                {"emailType": "rejection", "providerTemplate": "rejected_v2", "params": []}
            ]
        },
        format="json",
    )
    assert list(WhatsAppTemplate.objects.values_list("email_type", flat=True)) == ["rejection"]
    api(tech_admin).put(URL, {"providerName": "acmewa"}, format="json")  # no templates key: kept
    assert WhatsAppTemplate.objects.count() == 1


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"apiBaseUrl": "http://insecure.example"}, "apiBaseUrl"),
        ({"apiBaseUrl": "https://user:pw@host.example"}, "apiBaseUrl"),
        ({"apiBaseUrl": "javascript:alert(1)"}, "apiBaseUrl"),
        ({"senderNumber": "12"}, "senderNumber"),
        ({"providerName": "<script>"}, "providerName"),
        (
            {"templates": [{"emailType": "staff_password_reset", "providerTemplate": "x"}]},
            "templates.0",
        ),
        (
            {"templates": [{"emailType": "rejection", "providerTemplate": "bad name!"}]},
            "templates.0",
        ),
    ],
)
def test_settings_validation(company, tech_admin, api, body, field):
    resp = api(tech_admin).put(URL, body, format="json")
    problem = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert field in problem["fieldErrors"]


def test_sender_number_is_stored_as_e164(company, tech_admin, api):
    resp = api(tech_admin).put(URL, {"senderNumber": "98765 43210"}, format="json")
    assert resp.json()["senderNumber"] == "+919876543210"


# --- provider structure ----------------------------------------------------------------------


def test_the_only_adapter_is_disabled_and_sends_nothing():
    provider = get_provider(None)
    assert isinstance(provider, DisabledWhatsAppProvider)
    assert provider.send(object()).state == "channel_off"
    assert provider.parse_status(object()) == []


def test_signature_check_is_hmac_over_timestamp_and_body_and_strict():
    body, ts = b'{"x":1}', "1790000000"
    good = expected_signature(SECRET, body, ts)
    assert verify_signature(SECRET, body, "sha256=" + good, ts)
    assert verify_signature(SECRET, body, good, ts)
    assert not verify_signature(SECRET, body, "sha256=" + "0" * 64, ts)
    assert not verify_signature(SECRET, body + b" ", "sha256=" + good, ts)
    assert not verify_signature(SECRET, body, good, "1790000001")  # the timestamp is signed
    assert not verify_signature(SECRET, body, None, ts) and not verify_signature("", body, good, ts)
    assert not verify_signature("other", body, good, ts)
    assert not verify_signature(SECRET, body, good, "")


# --- webhook ---------------------------------------------------------------------------------


def post(client, body: bytes, signature=None, url=HOOK, header="HTTP_X_HUB_SIGNATURE_256", ts=None):
    extra = {header: signature} if signature else {}
    if ts is not None:
        extra["HTTP_X_WEBHOOK_TIMESTAMP"] = ts
    return client.post(url, body, content_type="application/json", **extra)


def signed_post(client, body: bytes, *, secret=SECRET, ts=None, **kw):
    ts = ts or now_ts()
    return post(client, body, sign(body, secret, ts), ts=ts, **kw)


def test_webhook_without_a_signature_is_401_and_logged(configured, anon_api):
    body = json.dumps({"entry": [{"from": "+919876543210", "text": "hello"}]}).encode()
    assert_problem(post(anon_api, body), 401, "SIGNATURE_INVALID")
    event = Event.objects.get(event_type="messaging.whatsapp.webhook_rejected")
    assert event.payload["reason"] == "missing_signature" and event.payload["size"] == len(body)
    assert "919876543210" not in repr(event.payload) and "hello" not in repr(event.payload)


def test_webhook_with_a_bad_signature_is_401_and_logged(configured, anon_api):
    body = b'{"a":1}'
    assert_problem(signed_post(anon_api, body, secret="wrong-secret"), 401, "SIGNATURE_INVALID")
    event = Event.objects.get(event_type="messaging.whatsapp.webhook_rejected")
    assert event.payload["reason"] == "bad_signature"
    assert not Event.objects.filter(event_type="messaging.whatsapp.webhook_received").exists()


def test_webhook_for_an_unconfigured_provider_looks_the_same(configured, anon_api):
    body = b'{"a":1}'
    resp = signed_post(anon_api, body, url="/api/v1/public/webhooks/whatsapp/unknown")
    assert_problem(resp, 401, "SIGNATURE_INVALID")


def test_webhook_with_a_good_signature_is_logged_by_size_and_changes_nothing(
    configured, company, anon_api
):
    body = json.dumps(
        {"statuses": [{"id": "wamid.1", "status": "delivered", "recipient": "+919876543210"}]}
    ).encode()
    before = (OutboundMessage.objects.count(), WhatsAppConfig.objects.get().updated_at)
    with structlog.testing.capture_logs() as logs:
        resp = signed_post(anon_api, body)
    assert resp.status_code == 200
    payload = resp.json()
    assert payload == {"received": True}
    assert_no_internal_fields(payload)
    assert resp["Cache-Control"] == "no-store"
    event = Event.objects.get(event_type="messaging.whatsapp.webhook_received")
    assert event.company_id == company.id
    assert event.payload == {"provider": "acmewa", "size": len(body)}
    assert (OutboundMessage.objects.count(), WhatsAppConfig.objects.get().updated_at) == before
    assert WhatsAppConfig.objects.get().active is False
    dumped = repr(logs) + repr(event.payload)
    for needle in ("919876543210", "wamid", SECRET, TOKEN):
        assert needle not in dumped


def test_webhook_signature_header_variants_and_case_of_provider(configured, anon_api):
    body = b'{"ok":true}'
    assert signed_post(anon_api, body, header="HTTP_X_SIGNATURE_256").status_code == 200
    other = "/api/v1/public/webhooks/whatsapp/AcmeWA"
    assert signed_post(anon_api, body, url=other).status_code == 200


def test_webhook_needs_no_idempotency_key_and_is_rate_limited(configured, anon_api, freeze_ist):
    freeze_ist("10-12-2026 10:00")  # one fixed rate-limit window, however slow the machine is
    body = b"{}"
    anon_api.auto_key = False
    assert signed_post(anon_api, body).status_code == 200
    codes = {post(anon_api, body, "sha256=bad").status_code for _ in range(70)}
    assert 429 in codes  # per-IP limit, so signature guessing is throttled


def test_webhook_rejects_an_oversized_body(configured, anon_api):
    body = b"x" * (1024 * 1024 + 1)
    resp = signed_post(anon_api, body)
    assert resp.status_code == 400 and resp.json()["code"] == "REQUEST_TOO_LARGE"


def test_a_config_without_a_secret_cannot_be_matched(company, tech_admin, api, anon_api):
    api(tech_admin).put(URL, {"providerName": "acmewa"}, format="json")  # no webhook secret
    body = b"{}"
    assert_problem(signed_post(anon_api, body, secret=""), 401, "SIGNATURE_INVALID")


# --- replay protection -----------------------------------------------------------------------


def test_webhook_needs_a_fresh_timestamp(configured, anon_api):
    body = b'{"a":1}'
    now = int(time.time())
    # missing timestamp header
    assert_problem(post(anon_api, body, sign(body, SECRET, str(now))), 401, "SIGNATURE_INVALID")
    reasons = lambda: list(  # noqa: E731
        Event.objects.filter(event_type="messaging.whatsapp.webhook_rejected").values_list(
            "payload__reason", flat=True
        )
    )
    assert reasons() == ["stale_timestamp"]
    for ts in (str(now - 600), str(now + 600), "yesterday", "-5"):  # too old, too new, junk
        resp = signed_post(anon_api, body, ts=ts)
        assert_problem(resp, 401, "SIGNATURE_INVALID")
    assert set(reasons()) == {"stale_timestamp"}
    assert signed_post(anon_api, body, ts=str(now - 200)).status_code == 200  # inside +-5 minutes
    assert signed_post(anon_api, body, ts=str(now + 200)).status_code == 200


def test_the_timestamp_is_part_of_the_signature(configured, anon_api):
    body = b'{"a":1}'
    now = int(time.time())
    sig = sign(body, SECRET, str(now - 100))
    assert_problem(post(anon_api, body, sig, ts=str(now)), 401, "SIGNATURE_INVALID")  # swapped
    assert post(anon_api, body, sig, ts=str(now - 100)).status_code == 200


def test_a_signature_cannot_be_reused(configured, anon_api):
    body = b'{"a":1}'
    ts = str(int(time.time()))
    sig = sign(body, SECRET, ts)
    assert post(anon_api, body, sig, ts=ts).status_code == 200
    again = post(anon_api, body, sig, ts=ts)
    assert_problem(again, 401, "SIGNATURE_INVALID")
    payloads = Event.objects.filter(event_type="messaging.whatsapp.webhook_rejected")
    assert [e.payload["reason"] for e in payloads] == ["replayed"]
    assert Event.objects.filter(event_type="messaging.whatsapp.webhook_received").count() == 1
    # only a hash of the signature is kept
    assert sig.removeprefix("sha256=") not in repr(list(WebhookReceipt.objects.values()))


def test_old_receipts_are_purged_when_a_new_request_arrives(configured, anon_api):
    from django.utils import timezone

    old = WebhookReceipt.objects.create(signature_hash="a" * 64)
    WebhookReceipt.objects.filter(pk=old.pk).update(
        received_at=timezone.now() - dt.timedelta(hours=2)
    )
    assert signed_post(anon_api, b"{}").status_code == 200
    assert not WebhookReceipt.objects.filter(signature_hash="a" * 64).exists()
    assert WebhookReceipt.objects.count() == 1
