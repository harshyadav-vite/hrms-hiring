import dataclasses
import datetime as dt
import io
import re
import uuid

import pytest
import structlog
import structlog.testing
from django.utils import timezone

from apps.jobs.factories import build_scoping_world
from apps.messaging import history, redaction, selectors
from apps.messaging.models import EmailTemplate
from core.models import Event, OutboundMessage
from core.testing.asserts import (
    assert_masked_email,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

SECRET_PASSWORD = "Reset-Secret-Pw-1234!"  # noqa: S105 - test-only value


def make_message(company, *, application=None, **kw) -> OutboundMessage:
    fields = {
        "channel": "email",
        "email_type": "interview_invitation",
        "to": ["asha.verma@example.org"],
        "subject": "Interview invitation",
        "body_html": "<p>Dear Asha, see you soon.</p>",
        "body_hash": "0" * 64,
        "state": "sent",
        "from_email": "careers@vdtc.co.in",
        "from_name": "VDTC Careers",
        "queued_at": timezone.now(),
    }
    fields.update(kw)
    if fields["state"] == "sent" and "sent_at" not in fields:
        fields["sent_at"] = fields["queued_at"]
    return OutboundMessage.objects.create(
        company=company, application_id=application.pk if application else None, **fields
    )


@pytest.fixture
def world(company):
    return build_scoping_world(company)


def url(tail="", company="vdtc"):
    return f"/api/v1/c/{company}/{tail}"


# --- (i) history for one candidate -----------------------------------------------------------


def test_history_shape_order_and_every_channel(world, api):
    now = timezone.now()
    old = make_message(world.company, application=world.a1, queued_at=now - dt.timedelta(days=2))
    newer = make_message(
        world.company, application=world.a1, email_type="rejection", subject="Sorry",
        queued_at=now - dt.timedelta(days=1), triggered_by=world.rec,
    )  # fmt: skip
    whatsapp = make_message(
        world.company, application=world.a1, channel="whatsapp", state="channel_off",
        email_type="interview_reminder", queued_at=now - dt.timedelta(hours=1),
    )  # fmt: skip
    make_message(world.company, application=world.a2)  # another application
    resp = api(world.rec).get(url(f"applications/{world.a1.pk}/messages"))
    assert resp.status_code == 200
    rows = resp.json()["results"]
    assert [r["id"] for r in rows] == [str(whatsapp.id), str(newer.id), str(old.id)]
    assert set(rows[0]) == {
        "id", "queuedAt", "sentAt", "emailType", "typeLabel", "subject", "fromEmail",
        "triggeredBy", "state", "channel",
    }  # fmt: skip
    assert rows[0]["channel"] == "whatsapp" and rows[0]["state"] == "channel_off"
    assert rows[1]["triggeredBy"] == (world.rec.full_name or world.rec.email)
    assert rows[2]["triggeredBy"] == "System" and rows[2]["typeLabel"] == "Interview invitation"
    only = api(world.rec).get(url(f"applications/{world.a1.pk}/messages?type=rejection")).json()
    assert [r["id"] for r in only["results"]] == [str(newer.id)]
    bad = api(world.rec).get(url(f"applications/{world.a1.pk}/messages?type=nonsense"))
    assert_problem(bad, 400, "VALIDATION_ERROR")


def test_history_permissions_and_visibility(world, outsider, api, company):
    path = url(f"applications/{world.a1.pk}/messages")
    for allowed in (world.hr, world.rec, world.hm):
        assert api(allowed).get(path).status_code == 200
    for denied in (world.panel_user, world.nobody):
        assert api(denied).get(path).status_code == 403
    # a hiring manager sees only the applications of their own department
    assert api(world.hm).get(url(f"applications/{world.a2.pk}/messages")).status_code == 404
    assert api(world.rec).get(url(f"applications/{world.a2.pk}/messages")).status_code == 200
    # a panel member never gets history, even for an application on their own panel
    assert (
        api(world.panel_user).get(url(f"applications/{world.ap_live.pk}/messages")).status_code
        == 403
    )
    assert_other_company_denied(api(outsider), "get", path)


def test_history_of_an_unknown_application_is_404(world, api):
    assert_problem(
        api(world.hr).get(url(f"applications/{uuid.uuid4()}/messages")), 404, "NOT_FOUND"
    )


# --- (i) summary and the 24 hour rule --------------------------------------------------------


def test_summary_shape_counts_and_already_sent(world, api):
    make_message(world.company, application=world.a1)
    make_message(world.company, application=world.a1)  # twice to one person counts once
    make_message(world.company, application=world.a2, email_type="rejection")
    make_message(world.company, application=world.an, state="failed")  # never reached anyone
    ids = [str(a.pk) for a in (world.a1, world.a2, world.an)]
    resp = api(world.rec).post(
        url("messages/summary"), {"applicationIds": ids, "emailType": "interview_invitation"},
        format="json",
    )  # fmt: skip
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"total", "notVisible", "byType", "alreadySent", "sentWithin24h"}
    assert body["total"] == 3 and body["notVisible"] == 0
    assert body["byType"] == [
        {"emailType": "interview_invitation", "label": "Interview invitation", "count": 1}
    ]
    assert len(body["alreadySent"]) == 1
    sent = body["alreadySent"][0]
    assert set(sent) == {"applicationId", "number", "candidateName", "lastSentAt"}
    assert sent["applicationId"] == str(world.a1.pk) and sent["number"] == world.a1.number
    assert sent["candidateName"] == world.a1.candidate.full_name
    assert body["sentWithin24h"] == [str(world.a1.pk)]
    # without a type: counts per type across the selection, no per-person lists
    every = (
        api(world.rec).post(url("messages/summary"), {"applicationIds": ids}, format="json").json()
    )
    assert {(r["emailType"], r["count"]) for r in every["byType"]} == {
        ("interview_invitation", 1),
        ("rejection", 1),
    }
    assert every["alreadySent"] == [] and every["sentWithin24h"] == []


def test_summary_24_hour_boundary(world, freeze_ist):
    now = freeze_ist("30-11-2026 10:00")
    inside = make_message(
        world.company, application=world.a1, queued_at=now - dt.timedelta(hours=23, minutes=59)
    )
    outside = make_message(
        world.company, application=world.a2, queued_at=now - dt.timedelta(hours=24, minutes=1)
    )
    ids = [world.a1.pk, world.a2.pk]
    assert history.recent_sends(ids, "interview_invitation") == {world.a1.pk}
    assert history.recent_sends(ids, "interview_invitation", hours=25) == {world.a1.pk, world.a2.pk}
    ctx = _ctx(world, world.rec)
    out = history.summary(ctx, ids, "interview_invitation")
    assert out["sent_within24h"] == [str(world.a1.pk)]
    assert {r["application_id"] for r in out["already_sent"]} == {
        str(world.a1.pk),
        str(world.a2.pk),
    }
    assert inside and outside


def test_recent_sends_uses_the_sent_time_and_ignores_failures(world, freeze_ist):
    now = freeze_ist("30-11-2026 10:00")
    # queued long ago, but only sent 2 hours ago (it was retried): counts
    make_message(
        world.company, application=world.a1,
        queued_at=now - dt.timedelta(days=3), sent_at=now - dt.timedelta(hours=2),
    )  # fmt: skip
    make_message(world.company, application=world.a2, state="failed", queued_at=now)
    make_message(world.company, application=world.an, state="queued", queued_at=now)
    got = selectors.recent_sends([world.a1.pk, world.a2.pk, world.an.pk], "interview_invitation")
    assert got == {world.a1.pk, world.an.pk}
    assert selectors.recent_sends([], "interview_invitation") == set()
    assert selectors.recent_sends([world.a1.pk], "rejection") == set()


def test_summary_filters_out_invisible_applications(world, api, other_company):
    from apps.applications.factories import ApplicationFactory
    from apps.jobs.factories import JobPostFactory

    foreign = ApplicationFactory(job_post=JobPostFactory(company=other_company, state="published"))
    make_message(world.company, application=world.a1)
    ids = [str(world.a1.pk), str(world.a2.pk), str(foreign.pk)]
    body = api(world.hm).post(
        url("messages/summary"), {"applicationIds": ids, "emailType": "interview_invitation"},
        format="json",
    ).json()  # fmt: skip
    # the HM sees a1 only: a2 (other department) and the other company's application drop out
    assert body["total"] == 1 and body["notVisible"] == 2
    assert [r["applicationId"] for r in body["alreadySent"]] == [str(world.a1.pk)]
    none = api(world.hm).post(
        url("messages/summary"), {"applicationIds": [str(world.a2.pk), str(foreign.pk)]},
        format="json",
    )  # fmt: skip
    assert_problem(none, 404, "NOT_FOUND")


def test_summary_validation_and_permissions(world, outsider, api):
    client = api(world.rec)
    too_many = [str(uuid.uuid4()) for _ in range(501)]
    assert_problem(
        client.post(url("messages/summary"), {"applicationIds": too_many}, format="json"),
        400, "VALIDATION_ERROR",
    )  # fmt: skip
    assert (
        client.post(url("messages/summary"), {"applicationIds": []}, format="json").status_code
        == 400
    )
    assert (
        client.post(
            url("messages/summary"),
            {"applicationIds": [str(world.a1.pk)], "emailType": "nonsense"},
            format="json",
        ).status_code
        == 400
    )
    exactly = [str(uuid.uuid4()) for _ in range(500)]
    assert_problem(  # 500 is accepted by the shape check; none are visible so it is a 404
        client.post(url("messages/summary"), {"applicationIds": exactly}, format="json"),
        404, "NOT_FOUND",
    )  # fmt: skip
    assert_permission_matrix(
        url("messages/summary"),
        "post",
        allowed=[world.hr, world.rec, world.hm],
        denied=[world.panel_user, world.nobody, outsider],
        data_factory=lambda u: {"applicationIds": [str(world.a1.pk)]},
    )


# --- the send log -----------------------------------------------------------------------------


def _ctx(world, user):
    from core.tenancy import build_context

    return build_context(user, world.company)


def test_log_permission_matrix(world, outsider, api):
    assert_permission_matrix(
        url("outbound-messages"),
        "get",
        allowed=[world.hr],
        denied=[world.rec, world.hm, world.panel_user, world.nobody, outsider],
    )
    assert_permission_matrix(
        url("outbound-messages/export"),
        "get",
        allowed=[world.hr],
        denied=[world.rec, world.hm, world.panel_user, outsider],
    )


def test_technical_admin_sees_the_log(world, tech_admin, api):
    assert api(tech_admin).get(url("outbound-messages")).status_code == 200


def test_log_lists_company_rows_only_with_filters_and_search(world, other_company, api):
    mine = make_message(world.company, application=world.a1, subject="Alpha invite")
    failed = make_message(world.company, state="failed", email_type="rejection", subject="Beta")
    make_message(other_company, subject="Other company secret subject")
    client = api(world.hr)
    body = client.get(url("outbound-messages")).json()
    assert body["count"] == 2
    row = next(r for r in body["results"] if r["id"] == str(mine.id))
    assert set(row) == {
        "id", "queuedAt", "sentAt", "emailType", "typeLabel", "to", "subject", "fromEmail",
        "triggeredBy", "state", "attempts", "channel",
    }  # fmt: skip
    assert "Other company" not in str(body)
    only_failed = client.get(url("outbound-messages?state=failed")).json()["results"]
    assert [r["id"] for r in only_failed] == [str(failed.id)]
    by_type = client.get(url("outbound-messages?emailType=rejection")).json()["results"]
    assert [r["id"] for r in by_type] == [str(failed.id)]
    found = client.get(url("outbound-messages?search=alpha")).json()["results"]
    assert [r["id"] for r in found] == [str(mine.id)]
    assert client.get(url("outbound-messages?state=nonsense")).status_code == 400
    assert client.get(url("outbound-messages?sort=-queuedAt&pageSize=25")).status_code == 200


def test_recipients_are_masked_for_a_viewer_without_contact_view(world):
    message = make_message(world.company, to=["asha.verma@example.org"], cc=["boss@vdtc.co.in"])
    ctx = _ctx(world, world.hr)
    assert history.can_see_contact(ctx)
    plain = history.row_payload(message, unmask=history.can_see_contact(ctx))
    assert plain["to"] == ["asha.verma@example.org"]
    # the same viewer without ``applications.contact.view`` (selector level)
    limited = dataclasses.replace(ctx, perms=ctx.perms - {"applications.contact.view"})
    assert not history.can_see_contact(limited)
    masked = history.row_payload(message, unmask=history.can_see_contact(limited))
    assert masked["to"] == ["as****@example.org"]
    assert_masked_email(masked["to"][0])
    detail = history.detail_payload(message, unmask=False, can_resend=True)
    assert detail["to"] == ["as****@example.org"] and detail["cc"] == ["bo****@vdtc.co.in"]
    assert "asha.verma" not in str(detail)


def test_error_text_does_not_leak_a_masked_address(world):
    message = make_message(
        world.company, state="failed", error="550 5.1.1 <asha.verma@example.org> does not exist"
    )
    detail = history.detail_payload(message, unmask=False, can_resend=False)
    assert "asha.verma" not in detail["error"] and "as****@example.org" in detail["error"]


def test_unmasked_log_views_are_recorded(world, api):
    make_message(world.company)
    api(world.hr).get(url("outbound-messages"))
    assert Event.objects.filter(event_type="pii.contact_viewed", company=world.company).count() == 1


def test_export_is_masked_escaped_and_has_no_body(world, api):
    make_message(world.company, subject='=HYPERLINK("http://evil")', body_html="<p>SECRET BODY</p>")
    resp = api(world.hr).get(url("outbound-messages/export?format=csv"))
    assert resp.status_code == 200
    text = resp.content.decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "SECRET BODY" not in text
    assert "Recipient" in text.splitlines()[0]
    xlsx = api(world.hr).get(url("outbound-messages/export?format=xlsx"))
    from openpyxl import load_workbook

    sheet = load_workbook(io.BytesIO(xlsx.content)).active
    assert [c.value for c in sheet[1]][:3] == ["Queued", "Sent", "Email type"]


# --- message detail ---------------------------------------------------------------------------


def test_detail_shape_and_access(world, outsider, api, other_company):
    linked = make_message(
        world.company, application=world.a1, subject="Hello",
        body_html='<p>Hi <a href="https://x.test">x</a></p><script>alert(1)</script>',
        attachments=[{"document_id": str(uuid.uuid4()), "filename": "offer.pdf"}],
        cc=["boss@vdtc.co.in"],
    )  # fmt: skip
    other_app = make_message(world.company, application=world.a2)
    loose = make_message(world.company)  # no application (a test send, a staff email)
    foreign = make_message(other_company)
    d = api(world.hr).get(url(f"outbound-messages/{linked.id}")).json()
    assert d["id"] == str(linked.id) and d["bodyHidden"] is False and d["canResend"] is True
    assert "<script" not in d["bodyHtml"] and 'href="https://x.test"' in d["bodyHtml"]
    assert d["attachments"][0]["filename"] == "offer.pdf"
    assert d["cc"] == ["boss@vdtc.co.in"] and d["attempts"] == 0
    # a recruiter: allowed for a visible application, no resend, never for others
    r = api(world.rec).get(url(f"outbound-messages/{linked.id}"))
    assert r.status_code == 200 and r.json()["canResend"] is False
    assert api(world.rec).get(url(f"outbound-messages/{other_app.id}")).status_code == 200
    assert_problem(api(world.rec).get(url(f"outbound-messages/{loose.id}")), 404, "NOT_FOUND")
    # a hiring manager of department 1 sees only their own application's messages
    assert api(world.hm).get(url(f"outbound-messages/{linked.id}")).status_code == 200
    assert_problem(api(world.hm).get(url(f"outbound-messages/{other_app.id}")), 404, "NOT_FOUND")
    # no history permission at all: 403. Another company: 404/403.
    assert api(world.panel_user).get(url(f"outbound-messages/{linked.id}")).status_code == 403
    assert_other_company_denied(api(outsider), "get", url(f"outbound-messages/{linked.id}"))
    assert_problem(api(world.hr).get(url(f"outbound-messages/{foreign.id}")), 404, "NOT_FOUND")
    assert_problem(api(world.hr).get(url(f"outbound-messages/{uuid.uuid4()}")), 404, "NOT_FOUND")


def test_recruiter_sees_masked_recipients_in_detail_and_history(world, api):
    message = make_message(world.company, application=world.a1, to=["asha.verma@example.org"])
    d = api(world.rec).get(url(f"outbound-messages/{message.id}")).json()
    assert d["to"] == ["as****@example.org"]


# --- hard gate: token-bearing bodies ---------------------------------------------------------


@pytest.fixture
def reset_mail(world):
    """A real staff password-reset email made through the accounts service, token inside. It is
    not delivered (delivery would strip the token from the stored body: see test_secret_redaction)."""
    from apps.accounts.services.passwords import send_reset_link

    user = world.rec
    assert send_reset_link(user.email, "127.0.0.1")
    row = OutboundMessage.objects.filter(email_type="staff_password_reset").latest("queued_at")
    token = re.search(r"/reset-password/([A-Za-z0-9_-]+)", row.body_html).group(1)
    return user, row, token


def test_reset_token_is_really_in_the_stored_body(reset_mail):
    _, row, token = reset_mail
    assert len(token) >= 30 and token in row.body_html  # why the hard gate exists


def test_password_reset_body_is_hidden_everywhere_it_is_shown(world, reset_mail, api):
    _, row, token = reset_mail
    client = api(world.hr)
    detail = client.get(url(f"outbound-messages/{row.id}"))
    assert detail.status_code == 200
    assert token not in detail.content.decode()
    d = detail.json()
    assert d["bodyHidden"] is True and "hidden" in d["bodyHtml"].lower()
    assert "reset-password" not in d["bodyHtml"]
    for tail in ("outbound-messages", "outbound-messages/export?format=csv"):
        assert token not in client.get(url(tail)).content.decode("utf-8-sig")
    # the (i) list of an application that carries such a message never has a body at all
    linked = make_message(world.company, application=world.a1, email_type="staff_password_reset",
                          body_html=row.body_html)  # fmt: skip
    history_body = api(world.rec).get(url(f"applications/{world.a1.pk}/messages")).content.decode()
    assert token not in history_body and str(linked.id) in history_body
    via_detail = api(world.rec).get(url(f"outbound-messages/{linked.id}")).content.decode()
    assert token not in via_detail
    # what was stored and sent is untouched (the recipient still gets a working link)
    row.refresh_from_db()
    assert token in row.body_html


def test_resend_of_a_password_reset_regenerates_a_fresh_link(world, reset_mail, api):
    from apps.accounts.models import PasswordResetToken

    user, original, old_token = reset_mail
    OutboundMessage.objects.filter(pk=original.pk).update(state="sent")
    before = OutboundMessage.objects.count()
    resp = api(world.hr).post(url(f"outbound-messages/{original.id}/resend"), {}, format="json")
    assert resp.status_code == 201, resp.content
    assert old_token not in resp.content.decode()
    assert OutboundMessage.objects.count() == before + 1
    fresh = OutboundMessage.objects.get(pk=resp.json()["id"])
    assert fresh.pk != original.pk and fresh.email_type == "staff_password_reset"
    new_token = re.search(r"/reset-password/([A-Za-z0-9_-]+)", fresh.body_html).group(1)
    assert new_token != old_token  # regenerated, never replayed
    original.refresh_from_db()
    assert old_token in original.body_html  # the original is untouched
    # the old link was replaced by the new one: only one live token for this user
    live = PasswordResetToken.objects.filter(
        user=user, used_at__isnull=True, expires_at__gt=timezone.now()
    )
    assert live.count() == 1
    from core.crypto import token_hash

    assert live.get().token_hash == token_hash(new_token)
    event = Event.objects.get(event_type="messaging.message.resent")
    assert event.payload["original_id"] == str(original.id) and event.payload["regenerated"] is True
    assert new_token not in str(event.payload) and old_token not in str(event.payload)


def test_resend_of_a_reset_for_a_deactivated_account_is_refused(world, reset_mail, api):
    from apps.accounts.models import User

    user, original, _ = reset_mail
    OutboundMessage.objects.filter(pk=original.pk).update(state="sent")
    User.objects.filter(pk=user.pk).update(status="inactive")
    before = OutboundMessage.objects.count()
    resp = api(world.hr).post(url(f"outbound-messages/{original.id}/resend"), {}, format="json")
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert OutboundMessage.objects.count() == before


def test_verification_codes_are_hidden_and_cannot_be_resent(world, api):
    otp = make_message(
        world.company, email_type="otp_code", subject="Your verification code for VDTC 482913",
        body_html="<p>Your code is <strong>482913</strong></p>",
    )  # fmt: skip
    client = api(world.hr)
    d = client.get(url(f"outbound-messages/{otp.id}")).json()
    assert d["bodyHidden"] is True and "482913" not in str(d)
    assert d["canResend"] is False and "verification code" in d["resendBlockedReason"].lower()
    rows = client.get(url("outbound-messages")).content.decode()
    assert "482913" not in rows
    before = OutboundMessage.objects.count()
    assert_problem(
        client.post(url(f"outbound-messages/{otp.id}/resend"), {}, format="json"),
        409, "STATE_NOT_ALLOWED",
    )  # fmt: skip
    assert OutboundMessage.objects.count() == before


def test_token_shaped_links_are_masked_in_other_messages(world, api):
    token = "Zx9fQ2mK7pLw3VnB8rTy5HcD1aGsE4uJ"
    message = make_message(
        world.company, application=world.a1, email_type="application_received",
        body_html=f'<p>Track it: <a href="https://hrms.example/status/{token}">'
                  f"https://hrms.example/status/{token}</a> or ?token={token}</p>",
    )  # fmt: skip
    d = api(world.hr).get(url(f"outbound-messages/{message.id}")).content.decode()
    assert token not in d and "hrms.example/status/" in d
    assert redaction.redact_body("rejection", "/a/short") == "/a/short"
    assert token in OutboundMessage.objects.get(pk=message.pk).body_html  # stored as sent


def test_log_output_never_contains_addresses_or_secrets(world, reset_mail, api):
    _, original, token = reset_mail
    OutboundMessage.objects.filter(pk=original.pk).update(state="sent")
    plain = make_message(world.company, application=world.a1, to=["asha.verma@example.org"])
    client = api(world.hr)
    with structlog.testing.capture_logs() as logs:
        client.get(url("outbound-messages"))
        client.get(url(f"outbound-messages/{plain.id}"))
        client.post(url(f"outbound-messages/{plain.id}/resend"), {}, format="json")
        client.post(url(f"outbound-messages/{original.id}/resend"), {}, format="json")
        api(world.rec).get(url(f"applications/{world.a1.pk}/messages"))
    dumped = repr(logs)
    for needle in ("asha.verma@example.org", token, SECRET_PASSWORD, "reset-password"):
        assert needle not in dumped, needle
    events = repr(list(Event.objects.values_list("payload", flat=True)))
    assert "asha.verma@example.org" not in events and token not in events


# --- resend of ordinary messages --------------------------------------------------------------


def test_resend_sends_the_same_words_even_after_the_template_changed(
    world, company, api, on_commit, mail_outbox
):
    from django.core import mail

    EmailTemplate.objects.create(
        company=company, email_type="interview_invitation", version=1,
        subject="Invitation v1 for {{ job_title }}", body_html="<p>Version one, {{ candidate_name }}</p>",
    )  # fmt: skip
    from core.messaging import send_email

    with on_commit():
        original = send_email(
            company_id=company.id, email_type="interview_invitation", to=["asha@example.org"],
            context={"candidate_name": "Asha", "job_title": "Associate"},
            application_id=world.a1.pk, triggered_by=world.rec,
        )  # fmt: skip
    EmailTemplate.objects.filter(company=company).update(active=False)
    EmailTemplate.objects.create(
        company=company, email_type="interview_invitation", version=2,
        subject="NEW subject", body_html="<p>NEW wording</p>",
    )  # fmt: skip
    original.refresh_from_db()
    assert original.state == "sent"
    with on_commit():
        resp = api(world.hr).post(url(f"outbound-messages/{original.id}/resend"), {}, format="json")
    assert resp.status_code == 201
    body = resp.json()
    assert body["id"] != str(original.id) and body["emailType"] == "interview_invitation"
    fresh = OutboundMessage.objects.get(pk=body["id"])
    assert fresh.subject == original.subject == "Invitation v1 for Associate"
    assert fresh.body_html == original.body_html and fresh.body_hash == original.body_hash
    assert fresh.application_id == world.a1.pk and fresh.to == ["asha@example.org"]
    assert fresh.triggered_by_id == world.hr.pk and fresh.state == "sent"
    assert mail.outbox[-1].subject == "Invitation v1 for Associate"
    assert "Version one, Asha" in mail.outbox[-1].alternatives[0][0]
    assert len(mail_outbox.for_type("interview_invitation")) == 2
    event = Event.objects.get(event_type="messaging.message.resent")
    assert event.subject_id == fresh.id and event.payload["original_id"] == str(original.id)


def test_resend_runs_twice_with_the_same_key_creates_one_row(world, api):
    original = make_message(world.company, application=world.a1)
    client = api(world.hr)
    key = "u17-resend-1234567"
    before = OutboundMessage.objects.count()
    first = client.post(url(f"outbound-messages/{original.id}/resend"), {}, format="json",
                        HTTP_IDEMPOTENCY_KEY=key)  # fmt: skip
    second = client.post(url(f"outbound-messages/{original.id}/resend"), {}, format="json",
                         HTTP_IDEMPOTENCY_KEY=key)  # fmt: skip
    assert first.status_code == second.status_code == 201
    assert second["Idempotent-Replay"] == "true" and first.json() == second.json()
    assert OutboundMessage.objects.count() == before + 1
    assert Event.objects.filter(event_type="messaging.message.resent").count() == 1


@pytest.mark.parametrize("state", ["queued", "sending"])
def test_resend_of_a_message_still_in_flight_is_refused(world, api, state):
    message = make_message(world.company, state=state)
    before = OutboundMessage.objects.count()
    assert_problem(
        api(world.hr).post(url(f"outbound-messages/{message.id}/resend"), {}, format="json"),
        409, "STATE_NOT_ALLOWED",
    )  # fmt: skip
    assert OutboundMessage.objects.count() == before


def test_a_failed_message_can_be_resent(world, api):
    message = make_message(world.company, state="failed", error_code="SEND_FAILED", error="x")
    assert (
        api(world.hr)
        .post(url(f"outbound-messages/{message.id}/resend"), {}, format="json")
        .status_code
        == 201
    )


def test_whatsapp_and_staff_messages_cannot_be_resent(world, api):
    for kw in (
        {"channel": "whatsapp", "state": "channel_off"},
        {"email_type": "staff_notification"},
        {"email_type": "staff_new_device"},
    ):
        message = make_message(world.company, **kw)
        assert_problem(
            api(world.hr).post(url(f"outbound-messages/{message.id}/resend"), {}, format="json"),
            409, "STATE_NOT_ALLOWED",
        )  # fmt: skip


def test_resend_permission_matrix_and_other_company(world, outsider, api, other_company):
    message = make_message(world.company, application=world.a1)
    path = url(f"outbound-messages/{message.id}/resend")
    assert_permission_matrix(
        path, "post", allowed=[world.hr], denied=[world.rec, world.hm, world.panel_user, outsider],
        data_factory=lambda u: {},
    )  # fmt: skip
    foreign = make_message(other_company)
    assert_problem(
        api(world.hr).post(url(f"outbound-messages/{foreign.id}/resend"), {}, format="json"),
        404, "NOT_FOUND",
    )  # fmt: skip


def test_resend_uses_the_default_sender_when_the_original_sender_is_gone(world, api):
    original = make_message(world.company, application=world.a1, sender_id=uuid.uuid4())
    resp = api(world.hr).post(url(f"outbound-messages/{original.id}/resend"), {}, format="json")
    assert resp.status_code == 201
    assert OutboundMessage.objects.get(pk=resp.json()["id"]).sender_id is None


def test_history_list_hides_codes_in_subjects_and_never_has_bodies(world, api):
    make_message(
        world.company, application=world.a1, email_type="otp_code",
        subject="Your verification code is 482913", body_html="<p>Code 482913</p>",
    )  # fmt: skip
    text = api(world.rec).get(url(f"applications/{world.a1.pk}/messages")).content.decode()
    assert "482913" not in text and "bodyHtml" not in text
