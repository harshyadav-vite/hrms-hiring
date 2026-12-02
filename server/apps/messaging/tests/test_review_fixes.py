"""Security review fixes (C6): stale secrets, search, rate limit, export and masking."""

import datetime as dt

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from apps.messaging import redaction
from apps.messaging.registrations import REDACTED_BODY
from apps.messaging.services import templates as services
from core.errors import ValidationFailed
from core.messaging import registry
from core.messaging.tasks import requeue_stale_messages
from core.models import Event, OutboundMessage

pytestmark = pytest.mark.django_db


@pytest.fixture
def ctx(company, hr_admin, ctx_for):
    return ctx_for(hr_admin, company)


def save(ctx, subject, body):
    return services.save_template(
        ctx, "rejection", subject=subject, body_html=body, expected_version=None, request=None
    )


def refused(ctx, subject, body, field="bodyHtml"):
    with pytest.raises(ValidationFailed) as caught:
        save(ctx, subject, body)
    assert field in caught.value.field_errors, caught.value.field_errors
    return caught.value


# --- L1: stuck "sending" rows ----------------------------------------------------------------


def make_stuck(company, email_type, **kw):
    row = OutboundMessage.objects.create(
        company=company,
        email_type=email_type,
        to=["asha@example.org"],
        subject=kw.get("subject", "Your code 482913"),
        body_html=kw.get("body_html", "<p>Code 482913</p>"),
        body_text="Code 482913",
        body_hash="0" * 64,
        state=OutboundMessage.STATE_SENDING,
    )
    OutboundMessage.objects.filter(pk=row.pk).update(
        updated_at=timezone.now() - dt.timedelta(hours=2)
    )
    return row


def test_a_stuck_secret_message_is_failed_and_cleaned_not_sent_again(company):
    otp = make_stuck(company, "otp_code")
    reset = make_stuck(
        company,
        "staff_password_reset",
        subject="Reset",
        body_html="<a>/reset-password/TOKENVALUE123</a>",
    )
    before = len(mail.outbox)
    out = requeue_stale_messages()
    assert out["reset_sending"] == 0 and len(mail.outbox) == before
    for row in (otp, reset):
        row.refresh_from_db()
        assert row.state == "failed" and row.error_code == "SEND_INTERRUPTED"
        assert row.body_html == REDACTED_BODY and row.body_text == ""
    assert "482913" not in otp.subject
    assert Event.objects.filter(event_type="messaging.message.body_redacted").count() == 2


def test_a_stuck_ordinary_message_is_queued_again(company):
    row = make_stuck(company, "rejection", subject="Hello", body_html="<p>Hello</p>")
    assert requeue_stale_messages()["reset_sending"] == 1
    row.refresh_from_db()
    assert row.state in ("queued", "sent") and row.body_html == "<p>Hello</p>"


def test_the_requeue_works_without_any_redactor_registered(company):
    registry.reset_for_tests()
    row = make_stuck(company, "otp_code")
    requeue_stale_messages()
    row.refresh_from_db()
    assert row.state != "failed" and row.body_html == "<p>Code 482913</p>"  # core alone: as before


# --- L2: search ------------------------------------------------------------------------------


def test_the_log_search_never_finds_a_secret_subject(company, hr_admin, api):
    secret = OutboundMessage.objects.create(
        company=company, email_type="otp_code", to=["a@example.org"], subject="Code 482913",
        body_html="x", body_hash="0" * 64, state="sent", from_email="careers@vdtc.co.in",
    )  # fmt: skip
    plain = OutboundMessage.objects.create(
        company=company, email_type="rejection", to=["a@example.org"], subject="Hello 482913",
        body_html="x", body_hash="0" * 64, state="sent", from_email="careers@vdtc.co.in",
    )  # fmt: skip
    client = api(hr_admin)
    found = client.get("/api/v1/c/vdtc/outbound-messages?search=482913").json()["results"]
    assert [r["id"] for r in found] == [str(plain.id)]
    assert secret.id not in [r["id"] for r in found]
    sender = client.get("/api/v1/c/vdtc/outbound-messages?search=careers%40vdtc").json()
    assert sender["count"] == 2
    export = client.get("/api/v1/c/vdtc/outbound-messages/export?format=csv&search=482913")
    assert b"Hello 482913" in export.content and b"Code 482913" not in export.content


# --- L3: test send rate limit ----------------------------------------------------------------


def test_test_send_is_limited_per_user(company, hr_admin, api):
    from apps.companies.models import SenderAddress

    SenderAddress.objects.create(
        company=company, from_name="VDTC", from_email="careers@vdtc.co.in", is_default=True
    )
    call_command("seed_email_templates", company="vdtc")
    client = api(hr_admin)
    codes = [
        client.post(
            "/api/v1/c/vdtc/email-templates/rejection/test-send", {}, format="json"
        ).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [202] * 10 and codes[10] == 429
    assert OutboundMessage.objects.filter(email_type="rejection").count() == 10


# --- L4: unmasked export is a contact view ---------------------------------------------------


def test_an_unmasked_export_records_a_contact_view_with_the_row_count(company, hr_admin, api):
    for n in range(3):
        OutboundMessage.objects.create(
            company=company, email_type="rejection", to=[f"a{n}@example.org"], subject="S",
            body_html="x", body_hash="0" * 64, state="sent",
        )  # fmt: skip
    resp = api(hr_admin).get("/api/v1/c/vdtc/outbound-messages/export?format=csv")
    assert resp.status_code == 200
    event = Event.objects.get(event_type="pii.contact_viewed")
    assert event.payload["rows"] == 3 and event.payload["screen"] == "Send log export"


# --- L6: token masking is limited to known patterns ------------------------------------------


def test_only_known_token_links_are_masked():
    slug = "https://vdtc.co.in/careers/v-d-tiwari-and-co/jobs/senior-audit-associate-2026"
    assert (
        redaction.redact_body("rejection", f'<a href="{slug}">x</a>') == f'<a href="{slug}">x</a>'
    )
    meet = "https://meet.example.com/very-long-meeting-room-name-abcdefgh"
    assert redaction.redact_body("rejection", meet) == meet
    token = "Zx9fQ2mK7pLw3VnB"
    for url in (f"/status/{token}", f"/reset-password/{token}", f"/confirm/{token}"):
        masked = redaction.redact_body("rejection", f"https://hrms.example{url}")
        assert token not in masked and masked.endswith(redaction.MASK)
    assert token not in redaction.redact_body("rejection", f"https://x.test/a?token={token}")
