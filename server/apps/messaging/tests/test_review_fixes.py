"""Security review fixes (C6): template bypasses, size cap, stale secrets, search, rate limit."""

import datetime as dt

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from apps.messaging import redaction
from apps.messaging.models import EmailTemplate
from apps.messaging.registrations import REDACTED_BODY, guard_rendered_email
from apps.messaging.services import templates as services
from core.errors import ValidationFailed
from core.messaging import registry, send_email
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


# --- H1a: nothing built across markup --------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "<p>{<i></i>% debug %}</p>",
        "<p>{%<b></b> debug %}</p>",
        "<p>{% de<i></i>bug %}</p>",
        "<p>{<i></i>{ candidate_name }}</p>",
        "<p>{{ candidate_name }<i></i>}</p>",
        "<p>{<script>x</script>% include 'x' %}</p>",
        "<p>{<span></span>% lorem %}</p>",
    ],
)
def test_tags_and_variables_cannot_be_built_across_markup(ctx, body):
    refused(ctx, "Subject", body)
    assert not EmailTemplate.objects.exists()


def test_the_subject_cannot_hide_a_tag_in_markup_either(ctx):
    refused(ctx, "{<i></i>% debug %}", "<p>x</p>", field="subject")


def test_a_second_sanitise_pass_changes_nothing_for_accepted_text(ctx):
    row, _ = save(
        ctx, "Hello {{ candidate_name }}", "<p>Dear {{ candidate_name }}</p><ul><li>x</li></ul>"
    )
    from apps.messaging.sanitizer import sanitize_html

    assert sanitize_html(row.body_html) == row.body_html


# --- H1b: filters ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "expression",
    [
        "candidate_name|safe",
        "candidate_name|safeseq",
        "candidate_name|escape",
        "candidate_name|force_escape",
        "candidate_name|pprint",
        "candidate_name|ljust:100000",
        "candidate_name|rjust:100000",
        "candidate_name|center:100000",
        "candidate_name|stringformat:'s'",
        "candidate_name|make_list",
        "candidate_name|truncatechars:99999",
        "candidate_name|add:'x'",
        "candidate_name|linebreaks",
        "candidate_name|urlize",
        "candidate_name|upper|safe",
    ],
)
def test_filters_outside_the_allow_list_are_refused(ctx, expression):
    refused(ctx, "S", "<p>{{ " + expression + " }}</p>")
    refused(
        ctx, "S", "<p>{% if candidate_name|" + expression.split("|", 1)[1] + " %}x{% endif %}</p>"
    )
    refused(ctx, "{{ " + expression + " }}", "<p>x</p>", field="subject")


@pytest.mark.parametrize(
    "expression",
    [
        "candidate_name",
        "candidate_name|upper",
        "candidate_name|default:'there'",
        "date_long|default:'soon'",
        "candidate_name|lower|capfirst",
        "candidate_name|title",
        "items|length",
        "items|join:', '",
        "venue|yesno:'yes,no'",
        "date_long|date_long",
    ],
)
def test_the_allowed_filters_still_work(ctx, expression):
    save(ctx, "S", "<p>{{ " + expression + " }}</p>")


def test_long_quoted_text_in_a_tag_is_refused(ctx):
    refused(ctx, "S", "<p>{{ candidate_name|default:'" + "A" * 70 + "' }}</p>")
    refused(ctx, "S", "<p>{% if candidate_name == '" + "B" * 70 + "' %}x{% endif %}</p>")


# --- H1c: tags -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tag",
    [
        "autoescape off",
        "debug",
        "lorem 5000 w",
        "widthratio a b 100000",
        "templatetag openblock",
        "now 'Y'",
        "cycle 'a' 'b'",
        "include 'x'",
        "extends 'x'",
        "comment",
        "url 'x'",
        "firstof a",
        "spaceless",
        "verbatim",
        "load static",
        "load i18n",
    ],
)
def test_tags_outside_the_allow_list_are_refused(ctx, tag):
    refused(ctx, "S", "<p>{% " + tag + " %}x</p>")


# --- H1d / e: rendered guard and size cap ------------------------------------------------------


def test_a_candidate_name_that_looks_like_a_link_arrives_escaped(company, ctx, on_commit):
    call_command("seed_email_templates", company="vdtc")
    name = '<a href="https://evil.test/login">Click here</a>'
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="application_received",
            to=["asha@example.org"],
            context={
                "candidate_name": name,
                "job_title": "Associate",
                "application_number": "X-1",
                "status_link": "https://hrms.example/status/abc",
            },
        )
    assert "&lt;a href=" in row.body_html
    assert 'href="https://evil.test' not in row.body_html


def test_the_render_guard_cleans_candidate_emails_and_leaves_staff_emails_alone():
    subject, html = guard_rendered_email(
        "rejection", "S", '<p onclick="x()">a</p><script>1</script><a href="javascript:1">l</a>'
    )
    assert html == "<p>a</p><a>l</a>"
    kept = '<a href="/c/vdtc/x">Open</a>'
    assert guard_rendered_email("staff_notification", "S", kept) == ("S", kept)


def test_an_oversized_render_is_refused_when_sending(company):
    big = "{% for a in items %}{% for b in items %}{% for c in items %}<li>row</li>{% endfor %}{% endfor %}{% endfor %}"
    EmailTemplate.objects.create(
        company=company, email_type="documents_requested", version=1, subject="S", body_html=big
    )
    before = OutboundMessage.objects.count()
    with pytest.raises(ValidationFailed) as caught:
        send_email(
            company_id=company.id,
            email_type="documents_requested",
            to=["asha@example.org"],
            context={"items": ["x"] * 70, "candidate_name": "A"},
        )
    assert caught.value.code == "EMAIL_TOO_LARGE"
    assert OutboundMessage.objects.count() == before


def test_the_preview_cannot_render_past_the_cap(ctx):
    loops = "{% for a in items %}{% for b in items %}{% for c in items %}"
    ends = "{% endfor %}{% endfor %}{% endfor %}"
    body = "<p>" + loops + ("{{ company_name }}" * 2500) + ends + "</p>"
    with pytest.raises(ValidationFailed) as caught:
        services.preview(ctx, "documents_requested", subject="S", body_html=body)
    assert "bodyHtml" in caught.value.field_errors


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
