import datetime as dt
from unittest import mock

import pytest
from django.core import mail
from django.test import override_settings
from django.utils import timezone

from core.errors import ValidationFailed
from core.messaging import (
    EMAIL_TYPES,
    Attachment,
    DisabledWhatsAppProvider,
    IcsEvent,
    RenderedTemplateSource,
    SenderCredentials,
    build_ics,
    register_sender_resolver,
    register_template_resolver,
    register_transport,
    registry,
    send_email,
)
from core.messaging.delivery import MAX_ATTEMPTS, DeliveryRetry, deliver
from core.messaging.tasks import deliver_message, requeue_stale_messages
from core.messaging.transports import TransportError
from core.models import JobRun, OutboundMessage
from core.testing.asserts import assert_event

pytestmark = pytest.mark.django_db

CONTEXT = {"candidate_name": "Ravi", "job_title": "Audit Associate", "application_number": "VDTC-AUD-2026-0001", "status_link": "https://hrms.example/status/abc"}  # fmt: skip


@pytest.fixture(autouse=True)
def _reset_registry():
    registry.reset_for_tests()
    yield
    registry.reset_for_tests()


def queue(company, **kw):
    kw.setdefault("email_type", "application_received")
    kw.setdefault("to", ["ravi@example.org"])
    kw.setdefault("context", CONTEXT)
    return send_email(company_id=company.id, **kw)


# --- queueing ---------------------------------------------------------------------------------------


def test_send_creates_a_queued_row_and_delivers_once_on_commit(company, on_commit, mail_outbox):
    with on_commit():
        row = queue(company)
        assert row.state == "queued" and len(mail.outbox) == 0  # never sent inline
    row.refresh_from_db()
    assert row.state == "sent" and row.sent_at and row.attempts == 1
    assert len(mail.outbox) == 1 and row.from_email == "no-reply@vdtc.co.in"
    assert mail_outbox.for_type("application_received") == [row]


def test_subject_and_body_are_rendered_now(company):
    row = queue(company)
    assert row.subject == "We received your application for Audit Associate"
    assert "VDTC-AUD-2026-0001" in row.body_html and "V. D. Tiwari &amp; Co." in row.body_html
    assert "VDTC-AUD-2026-0001" in row.body_text and "<p>" not in row.body_text
    assert row.body_hash and len(row.body_hash) == 64


def test_html_in_context_is_escaped_and_subject_is_one_line(company):
    row = queue(
        company,
        email_type="rejection",
        context={
            **CONTEXT,
            "candidate_name": "<script>alert(1)</script>",
            "job_title": "A\nB\r\nC",
        },
    )
    assert "<script>" not in row.body_html and "&lt;script&gt;" in row.body_html
    assert "\n" not in row.subject and row.subject == "Your application for A B C"


def test_every_email_type_has_a_working_default_template(company):
    context = {
        **CONTEXT, "code": "123456", "minutes": 10, "date_long": "01 Dec 2026", "time": "02:30 PM", "mode": "In person",
        "venue": "Office", "meeting_link": "", "round_name": "Round 1", "confirm_link": "https://x/c",
        "change_kind": "rescheduled", "old_date_long": "30 Nov 2026", "old_time": "10:00 AM",
        "due_date_long": "07 Dec 2026", "items": [{"label": "PAN", "reason": "blurred"}], "reference_no": "VDTC/HR/OL/2026-27/0001",
        "accept_by_long": "10 Dec 2026", "joining_date_long": "01 Jan 2027", "reset_link": "https://x/r",
        "when": "30-11-2026 10:00 AM", "ip": "1.2.3.4", "user_agent": "Edge", "title": "Hello", "body": "World", "link": "https://x/l",
    }  # fmt: skip
    assert len(EMAIL_TYPES) == 13
    for email_type in EMAIL_TYPES:
        ctx = dict(context)
        if email_type == "documents_requested":
            ctx["items"] = ["PAN card", "Degree"]
        row = queue(company, email_type=email_type, context=ctx)
        assert row.subject and "{{" not in row.subject and "{{" not in row.body_html
        assert row.body_text.strip(), email_type


def test_unknown_email_type_is_refused(company):
    with pytest.raises(ValidationFailed) as caught:
        queue(company, email_type="newsletter")
    assert caught.value.code == "EMAIL_TYPE_UNKNOWN"


def test_invalid_or_missing_recipient_is_refused(company):
    with pytest.raises(ValidationFailed):
        queue(company, to=["not an email"])
    with pytest.raises(ValidationFailed):
        queue(company, to=[])


def test_cc_and_bcc_only_on_company_domains(company):
    row = queue(company, cc=["hr@vdtc.co.in"], bcc=["boss@VDTC.co.in"])
    assert row.cc == ["hr@vdtc.co.in"] and row.bcc == ["boss@VDTC.co.in"]
    for field in ("cc", "bcc"):
        with pytest.raises(ValidationFailed) as caught:
            queue(company, **{field: ["someone@gmail.com"]})
        assert caught.value.code == "CC_DOMAIN_NOT_ALLOWED" and field in caught.value.field_errors
    assert OutboundMessage.objects.count() == 1


def test_dedupe_key_returns_the_same_row(company):
    first = queue(company, dedupe_key="reminder:abc:evening")
    second = queue(company, dedupe_key="reminder:abc:evening")
    assert first.pk == second.pk and OutboundMessage.objects.count() == 1


def test_dedupe_key_is_per_company(company, other_company):
    a = queue(company, dedupe_key="k")
    b = queue(other_company, dedupe_key="k")
    assert a.pk != b.pk


def test_template_resolver_overrides_the_file_fallback(company):
    register_template_resolver(
        lambda company_id, email_type: (
            RenderedTemplateSource(
                subject="Custom {{ job_title }}", body_html="<b>{{ candidate_name }}</b>"
            )
            if email_type == "rejection"
            else None
        )
    )
    assert queue(company, email_type="rejection").subject == "Custom Audit Associate"
    assert queue(company).subject.startswith("We received")  # other types still use files


def test_money_and_date_filters_work_in_templates(company):
    register_template_resolver(
        lambda c, t: RenderedTemplateSource(
            subject="x", body_html="{{ amount|inr }} {{ when|date_long }} {{ when|time12 }}"
        )
    )
    row = queue(
        company,
        context={"amount": 600000, "when": dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.UTC)},
    )
    assert row.body_html.strip() == "₹ 6,00,000 30 Nov 2026 02:30 PM"


# --- delivery -----------------------------------------------------------------------------------------


def test_deliver_twice_sends_once(company):
    row = queue(company)
    deliver(row.id)
    assert deliver(row.id) is None  # second run: no longer queued, nothing happens
    deliver_message(message_id=str(row.id))
    assert len(mail.outbox) == 1
    row.refresh_from_db()
    assert row.attempts == 1 and row.state == "sent"
    assert_event("messaging.message.sent", subject=row)


def test_delivered_mail_headers_reply_to_and_message_id(company):
    row = queue(company, cc=["hr@vdtc.co.in"])
    deliver(row.id)
    sent = mail.outbox[0]
    assert sent.to == ["ravi@example.org"] and sent.cc == ["hr@vdtc.co.in"]
    assert sent.reply_to == ["no-reply@vdtc.co.in"]  # J07: replies reach the sender mailbox
    assert "V. D. Tiwari" in sent.from_email
    row.refresh_from_db()
    assert row.provider_message_id.startswith("<")


def test_refused_sender_domain_fails_and_sends_nothing(company):
    register_sender_resolver(
        lambda company_id, sender_id: SenderCredentials(None, "hr@evil.example", "Evil")
    )
    row = queue(company)
    deliver(row.id)
    row.refresh_from_db()
    assert row.state == "failed" and row.error_code == "SENDER_DOMAIN_NOT_ALLOWED"
    assert mail.outbox == []
    assert_event("messaging.message.failed", subject=row)


def test_sender_domain_match_is_exact(company):
    register_sender_resolver(lambda c, s: SenderCredentials(None, "hr@sub.vdtc.co.in", "X"))
    row = queue(company)
    deliver(row.id)
    row.refresh_from_db()
    assert row.error_code == "SENDER_DOMAIN_NOT_ALLOWED"


def test_dev_extra_domain_allowed_outside_prod_but_refused_in_prod(company, settings):
    register_sender_resolver(lambda c, s: SenderCredentials(None, "tester@mailbox.test", "T"))
    settings.DEV_EXTRA_SENDER_DOMAINS = ["mailbox.test"]
    row = queue(company)
    deliver(row.id)
    row.refresh_from_db()
    assert row.state == "sent"
    settings.IS_PROD = True  # J04: never honoured in production
    second = queue(company, dedupe_key="again")
    deliver(second.id)
    second.refresh_from_db()
    assert second.state == "failed" and second.error_code == "SENDER_DOMAIN_NOT_ALLOWED"


def test_no_sender_fails(other_company):
    other_company.allowed_email_domains = []
    other_company.save()
    row = queue(other_company)
    deliver(row.id)
    row.refresh_from_db()
    assert row.state == "failed" and row.error_code == "NO_SENDER"


def test_non_prod_redirect_keeps_the_original_recipients(company, settings):
    settings.DEV_MAIL_REDIRECT_TO = "dev.inbox@mailbox.test"
    row = queue(company, cc=["hr@vdtc.co.in"])
    deliver(row.id)
    sent = mail.outbox[0]
    assert sent.to == ["dev.inbox@mailbox.test"] and sent.cc == [] and sent.bcc == []
    assert sent.extra_headers["X-HRMS-Original-To"] == "ravi@example.org"
    row.refresh_from_db()
    assert row.to == ["ravi@example.org"]  # the row keeps who it was really for
    assert row.redirected_to["to"] == ["ravi@example.org"] and row.redirected_to["cc"] == [
        "hr@vdtc.co.in"
    ]


def test_non_prod_smtp_without_redirect_is_refused(company, settings):
    settings.MAIL_TRANSPORT = "smtp"
    settings.DEV_MAIL_REDIRECT_TO = ""
    register_sender_resolver(lambda c, s: SenderCredentials(None, "hr@vdtc.co.in", "HR"))
    register_transport("smtp", lambda creds: mock.Mock(send=mock.Mock(return_value="id")))
    row = queue(company)
    deliver(row.id)
    row.refresh_from_db()
    assert row.state == "failed" and row.error_code == "DEV_REDIRECT_REQUIRED"


def test_missing_transport_fails_cleanly(company, settings):
    settings.MAIL_TRANSPORT = "pigeon"
    row = queue(company)
    deliver(row.id)
    row.refresh_from_db()
    assert row.error_code == "NO_TRANSPORT"


def test_transport_error_retries_then_fails(company):
    boom = mock.Mock(send=mock.Mock(side_effect=TransportError("connection refused")))
    register_transport("locmem", lambda creds: boom)
    row = queue(company)
    for attempt in range(1, MAX_ATTEMPTS):
        with pytest.raises(DeliveryRetry):
            deliver(row.id)
        row.refresh_from_db()
        assert row.state == "queued" and row.attempts == attempt
        assert row.error_code == "SEND_FAILED"
    with pytest.raises(DeliveryRetry):
        deliver(row.id)
    row.refresh_from_db()
    assert row.state == "failed" and row.attempts == MAX_ATTEMPTS
    assert_event("messaging.message.failed", subject=row)
    assert deliver(row.id) is None  # a failed message is final


def test_transport_recovers_on_a_later_attempt(company):
    calls = {"n": 0}

    def flaky(envelope):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TransportError("temporary")
        return "<ok@x>"

    register_transport("locmem", lambda creds: mock.Mock(send=flaky))
    row = queue(company)
    with pytest.raises(DeliveryRetry):
        deliver(row.id)
    deliver(row.id)
    row.refresh_from_db()
    assert row.state == "sent" and row.attempts == 2 and row.provider_message_id == "<ok@x>"


def test_imap_sent_copy_failure_does_not_fail_the_email(company):
    transport = mock.Mock(
        send=mock.Mock(return_value="<id@x>"), append_to_sent=mock.Mock(side_effect=OSError)
    )
    register_transport("locmem", lambda creds: transport)
    register_sender_resolver(
        lambda c, s: SenderCredentials(None, "hr@vdtc.co.in", "HR", imap={"host": "imap.x"})
    )
    row = queue(company)
    deliver(row.id)
    row.refresh_from_db()
    assert row.state == "sent" and transport.append_to_sent.called


def test_attachments_are_loaded_from_documents(company):
    from core import storage

    pdf = b"%PDF-1.4\n%%EOF"
    doc = storage.put_file(
        data=pdf,
        filename="offer.pdf",
        allowed={"pdf"},
        max_bytes=1000,
        owner_type="t",
        company=company,
    )
    row = queue(company, attachments=[Attachment(doc.id, "Offer Letter.pdf")])
    deliver(row.id)
    name, data, ctype = mail.outbox[0].attachments[0]
    assert name == "Offer Letter.pdf" and data == pdf and ctype == "application/pdf"


def test_nothing_is_sent_after_the_company_is_deactivated(company):
    """U61 (AS-283): a message queued before deactivation fails with a reason, the requeue task
    cannot bring it back, and a one-time code (needed to read the status page) still goes."""
    row = queue(company)
    code = queue(company, email_type="otp_code", context={**CONTEXT, "otp_code": "123456"})
    company.status = "inactive"
    company.save(update_fields=["status"])
    OutboundMessage.objects.filter(pk=row.pk).update(
        updated_at=timezone.now() - dt.timedelta(hours=1)
    )
    assert requeue_stale_messages()["requeued"] == 1  # the code row is fresh, not stale
    row.refresh_from_db()
    assert row.state == "failed" and row.error_code == "COMPANY_INACTIVE" and row.sent_at is None
    assert mail.outbox == []
    assert_event("messaging.message.failed", subject=row)
    deliver(code.id)
    code.refresh_from_db()
    assert code.state == "sent" and len(mail.outbox) == 1


def test_whatsapp_channel_is_off():
    result = DisabledWhatsAppProvider().send(object())
    assert result.state == "channel_off" and DisabledWhatsAppProvider().parse_status(None) == []


def test_non_email_channel_is_marked_channel_off(company):
    row = queue(company)
    OutboundMessage.objects.filter(pk=row.pk).update(channel="whatsapp")
    deliver(row.id)
    row.refresh_from_db()
    assert row.state == "channel_off" and mail.outbox == []


def test_file_transport_writes_an_eml(company, settings, tmp_path):
    settings.MAIL_TRANSPORT = "file"
    settings.MAIL_FILE_DIR = str(tmp_path)
    row = queue(company)
    deliver(row.id)
    files = list(tmp_path.glob("*.eml"))
    assert len(files) == 1
    assert b"We received your application" in files[0].read_bytes()


# --- requeue --------------------------------------------------------------------------------------------


def test_requeue_picks_only_stale_queued_rows(company):
    fresh = queue(company, dedupe_key="fresh")
    stale = queue(company, dedupe_key="stale")
    sent = queue(company, dedupe_key="sent")
    old = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=11)
    OutboundMessage.objects.filter(pk__in=[stale.pk, sent.pk]).update(updated_at=old)
    OutboundMessage.objects.filter(pk=sent.pk).update(state="sent")
    requeue_stale_messages()
    for row in (fresh, stale, sent):
        row.refresh_from_db()
    assert stale.state == "sent" and len(mail.outbox) == 1  # only the stale queued one went out
    assert fresh.state == "queued" and sent.state == "sent"
    assert JobRun.objects.get(name="core.requeue_stale_messages").counts["requeued"] == 1


def test_requeue_resets_rows_stuck_in_sending(company):
    row = queue(company)
    old = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=45)
    OutboundMessage.objects.filter(pk=row.pk).update(state="sending", updated_at=old)
    requeue_stale_messages()
    row.refresh_from_db()
    assert row.state == "sent"


# --- ICS ------------------------------------------------------------------------------------------------


def event(**kw):
    base = dict(
        uid="int-1@hrms", starts_at=dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC),
        ends_at=dt.datetime(2026, 12, 1, 9, 45, tzinfo=dt.UTC), summary="Interview, Round 1",
        location="Office; 2nd floor", description="Bring ID\nBe on time",
    )  # fmt: skip
    base.update(kw)
    return IcsEvent(**base)


def test_ics_is_written_in_ist_with_a_timezone_definition():
    text = build_ics(event(), organizer_email="hr@vdtc.co.in").decode()
    assert "DTSTART;TZID=Asia/Kolkata:20261201T143000" in text  # 09:00 UTC = 02:30 PM IST
    assert "DTEND;TZID=Asia/Kolkata:20261201T151500" in text
    assert "BEGIN:VTIMEZONE" in text and "TZOFFSETTO:+0530" in text
    assert "METHOD:REQUEST" in text and "STATUS:CONFIRMED" in text
    assert "ORGANIZER:mailto:hr@vdtc.co.in" in text and "UID:int-1@hrms" in text
    assert "SUMMARY:Interview\\, Round 1" in text and "LOCATION:Office\\; 2nd floor" in text
    assert "DESCRIPTION:Bring ID\\nBe on time" in text
    assert text.endswith("\r\n") and "\n" not in text.replace("\r\n", "")
    assert "Z\r\n" not in text.split("DTSTART")[1].split("\r\n")[0]  # not a UTC time


def test_ics_cancel_and_sequence():
    text = build_ics(event(cancelled=True, sequence=2), organizer_email="hr@vdtc.co.in").decode()
    assert "METHOD:CANCEL" in text and "STATUS:CANCELLED" in text and "SEQUENCE:2" in text


def test_ics_long_lines_are_folded():
    text = build_ics(event(description="x" * 300), organizer_email="hr@vdtc.co.in").decode()
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))


def test_invite_is_attached_to_the_email(company):
    row = queue(company, email_type="interview_invitation", ics=event(), context={**CONTEXT, "date_long": "01 Dec 2026", "time": "02:30 PM", "mode": "In person", "round_name": "Round 1", "confirm_link": "https://x"})  # fmt: skip
    deliver(row.id)
    name, data, ctype = mail.outbox[0].attachments[0]
    text = data if isinstance(data, str) else data.decode()  # Django decodes text/* parts
    assert name == "invite.ics" and ctype == "text/calendar; method=REQUEST"
    assert "DTSTART;TZID=Asia/Kolkata:20261201T143000" in text
    assert "ORGANIZER:mailto:no-reply@vdtc.co.in" in text  # the sender mailbox organises


def test_ics_round_trips_through_json():
    original = event()
    assert IcsEvent.from_json(original.to_json()) == original


@override_settings(MAIL_TRANSPORT="locmem")
def test_staff_types_need_no_candidate_context(company):
    row = queue(
        company, email_type="staff_notification", context={"title": "Hello", "body": "", "link": ""}
    )
    assert row.subject == "Hello"
