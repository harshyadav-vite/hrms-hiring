"""After delivery the stored body of a secret-bearing email holds no code or link."""

from unittest import mock

import pytest
from django.core import mail

from apps.messaging import registrations
from apps.messaging.registrations import REDACTED_BODY
from core.messaging import register_transport, registry, send_email
from core.messaging.delivery import MAX_ATTEMPTS, DeliveryRetry, deliver
from core.messaging.transports import TransportError
from core.models import Event, OutboundMessage

pytestmark = pytest.mark.django_db

CODE = "482913"
LINK_TOKEN = "Xk3Qw9Zt2Lm7Pv5Rb8Nc4Hd6Jf1Gs0Ya"
LINK = f"https://hrms.example/reset-password/{LINK_TOKEN}"


@pytest.fixture(autouse=True)
def _registry_restored():
    yield
    registry.reset_for_tests()
    registrations.register_messaging()


def send_otp(company):
    return send_email(
        company_id=company.id,
        email_type="otp_code",
        to=["asha@example.org"],
        context={"code": CODE, "minutes": "10"},
    )


def send_reset(company):
    return send_email(
        company_id=company.id,
        email_type="staff_password_reset",
        to=["staff@vdtc.co.in"],
        context={"reset_link": LINK, "minutes": "30"},
    )


def test_delivered_otp_leaves_no_code_in_the_database(company, on_commit):
    with on_commit():
        row = send_otp(company)
        assert CODE in row.body_html  # queued: the real body is still there to be sent
    sent = mail.outbox[-1]
    assert CODE in sent.body or CODE in sent.alternatives[0][0]  # the recipient got the real code
    row.refresh_from_db()
    assert row.state == "sent"
    assert CODE not in row.subject + row.body_html + row.body_text
    assert row.body_html == REDACTED_BODY and row.body_hash  # hash stays
    stored = OutboundMessage.objects.values_list("subject", "body_html", "body_text").get(pk=row.pk)
    assert CODE not in " ".join(stored)
    event = Event.objects.get(event_type="messaging.message.body_redacted")
    assert event.subject_id == row.id and CODE not in repr(event.payload)


def test_delivered_password_reset_leaves_no_link_in_the_database(company, on_commit):
    with on_commit():
        row = send_reset(company)
    assert LINK_TOKEN in mail.outbox[-1].alternatives[0][0]
    row.refresh_from_db()
    assert LINK_TOKEN not in row.body_html + row.body_text + row.subject
    assert "reset-password" not in row.body_html
    assert Event.objects.filter(event_type="messaging.message.body_redacted").count() == 1


def test_an_ordinary_email_keeps_its_body(company, on_commit):
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="rejection",
            to=["asha@example.org"],
            context={"candidate_name": "Asha", "job_title": "Associate"},
        )
    row.refresh_from_db()
    assert row.state == "sent" and "Asha" in row.body_html and row.body_html != REDACTED_BODY
    assert not Event.objects.filter(event_type="messaging.message.body_redacted").exists()


def test_a_retry_still_sends_the_real_body_and_redaction_comes_after(company):
    seen = []

    def flaky(envelope):
        seen.append(envelope.html)
        if len(seen) == 1:
            raise TransportError("temporary")
        return "<ok@x>"

    register_transport("locmem", lambda creds: mock.Mock(send=flaky))
    row = send_otp(company)
    with pytest.raises(DeliveryRetry):
        deliver(row.id)
    row.refresh_from_db()
    assert row.state == "queued" and CODE in row.body_html  # not redacted while it may be retried
    deliver(row.id)
    row.refresh_from_db()
    assert row.state == "sent" and len(seen) == 2
    assert CODE in seen[0] and CODE in seen[1]  # both attempts carried the real code
    assert CODE not in row.body_html and row.body_html == REDACTED_BODY


def test_a_message_that_failed_for_good_is_redacted_too(company):
    register_transport(
        "locmem", lambda creds: mock.Mock(send=mock.Mock(side_effect=TransportError("down")))
    )
    row = send_reset(company)
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(DeliveryRetry):
            deliver(row.id)
        row.refresh_from_db()
        if row.state == "queued":
            assert LINK_TOKEN in row.body_html
    assert row.state == "failed"
    assert LINK_TOKEN not in row.body_html and row.body_html == REDACTED_BODY


def test_a_failing_redactor_never_undoes_a_delivery(company, on_commit):
    registry.register_post_delivery(mock.Mock(side_effect=RuntimeError("boom")))
    with on_commit():
        row = send_otp(company)
    row.refresh_from_db()
    assert row.state == "sent"
    assert CODE not in row.body_html  # ours still applied; the broken one was skipped


def test_resend_after_redaction_still_regenerates_or_refuses(company, hr_admin, api, on_commit):
    from apps.accounts.services.passwords import send_reset_link

    with on_commit():
        assert send_reset_link(hr_admin.email, "127.0.0.1")
        otp = send_otp(company)
    reset = OutboundMessage.objects.filter(email_type="staff_password_reset").latest("queued_at")
    assert reset.state == "sent" and reset.body_html == REDACTED_BODY
    client = api(hr_admin)
    ok = client.post(f"/api/v1/c/vdtc/outbound-messages/{reset.id}/resend", {}, format="json")
    assert ok.status_code == 201
    refused = client.post(f"/api/v1/c/vdtc/outbound-messages/{otp.id}/resend", {}, format="json")
    assert refused.status_code == 409 and refused.json()["code"] == "STATE_NOT_ALLOWED"
