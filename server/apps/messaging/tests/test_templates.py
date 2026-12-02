import re

import pytest
from django.core import mail
from django.core.management import call_command

from apps.companies.models import SenderAddress
from apps.messaging import selectors, templating
from apps.messaging.merge_fields import (
    CANDIDATE_TYPES,
    allowed_keys,
    sample_context,
)
from apps.messaging.models import EmailTemplate
from apps.messaging.seeds import SEEDS
from apps.messaging.services import templates as services
from core.errors import ValidationFailed
from core.messaging import send_email
from core.models import Event, OutboundMessage
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def url(tail="", company="vdtc"):
    return f"/api/v1/c/{company}/email-templates{tail}"


@pytest.fixture
def ctx(company, hr_admin, ctx_for):
    return ctx_for(hr_admin, company)


@pytest.fixture
def seeded(company, other_company):
    call_command("seed_email_templates")
    return company


def add_version(company, email_type, subject, body, user=None):
    """The way the service saves it: a new version, the only active one."""
    last = (
        EmailTemplate.objects.filter(company=company, email_type=email_type)
        .order_by("-version")
        .first()
    )
    EmailTemplate.objects.filter(company=company, email_type=email_type).update(active=False)
    return EmailTemplate.objects.create(
        company=company,
        email_type=email_type,
        version=(last.version if last else 0) + 1,
        subject=subject,
        body_html=body,
        active=True,
        created_by=user,
        updated_by=user,
    )


# --- resolver --------------------------------------------------------------------------------


def test_resolver_picks_the_latest_active_company_version(company, on_commit):
    add_version(company, "rejection", "Old subject", "<p>Old text for {{ candidate_name }}</p>")
    add_version(company, "rejection", "New subject", "<p>New text for {{ candidate_name }}</p>")
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="rejection",
            to=["asha@example.org"],
            context={"candidate_name": "Asha"},
        )
    row.refresh_from_db()
    assert row.subject == "New subject"
    assert "New text for Asha" in row.body_html and "Old text" not in row.body_html
    assert mail.outbox[-1].subject == "New subject"


def test_another_companys_template_is_never_used(company, other_company, on_commit):
    add_version(other_company, "rejection", "VITE ONLY", "<p>VITE ONLY wording</p>")
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="rejection",
            to=["asha@example.org"],
            context={"candidate_name": "Asha", "job_title": "Associate"},
        )
    assert "VITE ONLY" not in row.subject + row.body_html  # core's file template is used
    assert "Associate" in row.body_html


def test_staff_types_always_use_the_built_in_files(company):
    from apps.messaging.registrations import resolve_db_template

    EmailTemplate.objects.create(
        company=company, email_type="staff_password_reset", version=1, subject="x", body_html="y"
    )
    assert resolve_db_template(company.id, "staff_password_reset") is None


def test_inactive_old_versions_are_not_used(company):
    from apps.messaging.registrations import resolve_db_template

    add_version(company, "rejection", "v1", "<p>one</p>")
    add_version(company, "rejection", "v2", "<p>two</p>")
    assert resolve_db_template(company.id, "rejection").subject == "v2"
    assert EmailTemplate.objects.filter(company=company, active=True).count() == 1


# --- seeds -----------------------------------------------------------------------------------


def test_seed_creates_ten_per_company_and_is_idempotent(company, other_company):
    call_command("seed_email_templates")
    assert EmailTemplate.objects.filter(company=company).count() == 10
    assert EmailTemplate.objects.filter(company=other_company).count() == 10
    assert set(
        EmailTemplate.objects.filter(company=company).values_list("email_type", flat=True)
    ) == set(CANDIDATE_TYPES)
    first_ids = set(EmailTemplate.objects.values_list("id", flat=True))
    events = Event.objects.filter(event_type="messaging.template.seeded").count()
    call_command("seed_email_templates")  # runs twice
    assert set(EmailTemplate.objects.values_list("id", flat=True)) == first_ids
    assert Event.objects.filter(event_type="messaging.template.seeded").count() == events
    assert not EmailTemplate.objects.exclude(version=1).exists()


def test_seed_never_overwrites_edited_wording(company):
    add_version(company, "rejection", "Mine", "<p>My own words</p>")
    call_command("seed_email_templates", company="vdtc")
    row = EmailTemplate.objects.get(company=company, email_type="rejection", active=True)
    assert row.subject == "Mine" and row.version == 1


def test_seed_command_rejects_unknown_company(db):
    from django.core.management import CommandError

    with pytest.raises(CommandError):
        call_command("seed_email_templates", company="nope")


@pytest.mark.parametrize("email_type", CANDIDATE_TYPES)
def test_seed_wording_renders_with_sample_values_and_is_clean(email_type, company):
    subject, body = SEEDS[email_type]
    checked = templating.check_source(email_type, subject, body)
    assert checked.unknown_variables == [], checked.unknown_variables
    context = sample_context(email_type, company_name=company.name)
    rendered_subject, rendered_html = templating.render_preview(
        email_type, checked.subject, checked.body_html, context
    )
    assert "{{" not in rendered_subject + rendered_html and "{%" not in rendered_html
    assert "reply" not in rendered_html.lower().split()
    assert company.name.replace("&", "&amp;") in rendered_html
    if email_type != "otp_code":  # candidates are sent to the status page, not asked to reply
        assert context["status_link"] in rendered_html
    assert "salary" not in (rendered_subject + rendered_html).lower()
    assert "<script" not in rendered_html


def test_seeded_dates_and_times_read_the_house_way(company, seeded, on_commit):
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="interview_invitation",
            to=["asha@example.org"],
            context=sample_context("interview_invitation", company_name=company.name),
        )
    assert "30 Nov 2026" in row.body_html and "02:30 PM" in row.body_html
    assert not re.search(r"\d{2}-\d{2}-\d{4}", row.body_html)


def test_send_email_after_seeding_renders_the_db_text(company, seeded, on_commit, mail_outbox):
    stored = EmailTemplate.objects.get(company=company, email_type="rejection", active=True)
    EmailTemplate.objects.filter(pk=stored.pk).update(
        subject="Seeded subject for {{ job_title }}",
        body_html="<p>From the DB, {{ candidate_name }}.</p>",
    )
    with on_commit():
        send_email(
            company_id=company.id,
            email_type="rejection",
            to=["asha@example.org"],
            context={"candidate_name": "Asha", "job_title": "Associate"},
        )
    sent = mail_outbox.for_type("rejection")[-1]
    assert sent.subject == "Seeded subject for Associate"
    assert "From the DB, Asha." in sent.body_html
    assert mail.outbox[-1].subject == "Seeded subject for Associate"


def test_merged_values_cannot_add_markup(company, seeded, on_commit):
    name = '<script>alert(1)</script><img src=x onerror=alert(2)>"quoted"'
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="application_received",
            to=["asha@example.org"],
            context={**sample_context("application_received", company_name=company.name),
                     "candidate_name": name, "job_title": "<b>Boss</b>"},
        )  # fmt: skip
    assert "<script" not in row.body_html and "<img" not in row.body_html
    assert "&lt;script&gt;" in row.body_html and "&lt;b&gt;Boss&lt;/b&gt;" in row.body_html
    assert "<script" not in row.subject  # the subject is plain text, one line


# --- save: versions, sanitising, stale ------------------------------------------------------


def test_save_creates_a_new_version_and_strips_script(ctx, company):
    row, created = services.save_template(
        ctx,
        "rejection",
        subject="Hello {{ candidate_name }}",
        body_html='<p onclick="x()">Dear {{ candidate_name }}</p><script>alert(1)</script>',
        expected_version=None,
        request=None,
    )
    assert created and row.version == 1
    assert "<script" not in row.body_html and "onclick" not in row.body_html
    assert row.body_html == "<p>Dear {{ candidate_name }}</p>"
    nxt, created = services.save_template(
        ctx, "rejection", subject="Hello again", body_html="<p>Second</p>",
        expected_version=1, request=None,
    )  # fmt: skip
    assert created and nxt.version == 2
    assert list(
        EmailTemplate.objects.filter(company=company, email_type="rejection")
        .order_by("version")
        .values_list("active", flat=True)
    ) == [False, True]


def test_saving_the_same_text_again_makes_no_new_version(ctx, company):
    args = dict(subject="S", body_html="<p>Body</p>", expected_version=None, request=None)
    services.save_template(ctx, "rejection", **args)
    again, created = services.save_template(ctx, "rejection", **args)
    assert not created and again.version == 1
    assert EmailTemplate.objects.filter(company=company).count() == 1


def test_save_rejects_stale_version(ctx):
    from core.errors import StaleWrite

    services.save_template(
        ctx, "rejection", subject="S", body_html="<p>One</p>", expected_version=None, request=None
    )
    with pytest.raises(StaleWrite):
        services.save_template(
            ctx, "rejection", subject="S2", body_html="<p>Two</p>", expected_version=0, request=None
        )


@pytest.mark.parametrize(
    ("subject", "body", "field"),
    [
        ("", "<p>x</p>", "subject"),
        ("S", "", "bodyHtml"),
        ("S", "<script>x</script>", "bodyHtml"),
        ("S", "<p>{% include 'x' %}</p>", "bodyHtml"),
        ("S", "<p>{% if x %}no end</p>", "bodyHtml"),
        ("S", "<p>{% load static %}</p>", "bodyHtml"),
        ("{% debug %}", "<p>x</p>", "subject"),
        ("S", "<p>{{ candidate_name.__class__ }}</p>", "bodyHtml"),
        ("S" * 300, "<p>x</p>", "subject"),
    ],
)
def test_save_validates_input(ctx, subject, body, field):
    from core.errors import ValidationFailed

    with pytest.raises(ValidationFailed) as caught:
        services.save_template(
            ctx, "rejection", subject=subject, body_html=body, expected_version=None, request=None
        )
    assert field in caught.value.field_errors


def test_an_unknown_merge_field_is_refused_at_save_and_in_the_preview(ctx):
    for call in (
        lambda: save(ctx, "S", "<p>{{ nonsense }}</p>"),
        lambda: services.preview(ctx, "rejection", subject="S", body_html="<p>{{ nonsense }}</p>"),
    ):
        with pytest.raises(ValidationFailed) as caught:
            call()
        assert "nonsense" in caught.value.field_errors["bodyHtml"][0]
    assert not EmailTemplate.objects.exists()


def save(ctx, subject, body):
    return services.save_template(
        ctx, "rejection", subject=subject, body_html=body, expected_version=None, request=None
    )


def test_merge_fields_per_type_match_the_contract():
    assert {"code", "minutes"} <= allowed_keys("otp_code")
    assert {"date_long", "time", "mode", "venue", "meeting_link", "round_name", "confirm_link"} <= (
        allowed_keys("interview_invitation")
    )
    assert {"where_html", "signature_html"} <= allowed_keys("interview_invitation")
    assert {"change_kind", "old_date_long", "old_time", "details_html"} <= allowed_keys(
        "interview_changed"
    )
    assert {"reminder_subject", "reminder_intro_html"} <= allowed_keys("interview_reminder")
    assert {"due_date_long", "items_html", "items_text"} <= allowed_keys("documents_requested")
    assert {"items_html"} <= allowed_keys("documents_reupload")
    assert {"reference_no", "accept_by_long", "joining_date_long"} <= allowed_keys("offer_letter")
    for email_type in CANDIDATE_TYPES:
        assert not any("salary" in k for k in allowed_keys(email_type))


# --- API -------------------------------------------------------------------------------------


def test_permission_matrix(seeded, hr_admin, recruiter, hiring_manager, panel_user, outsider):
    for tail in ("", "/rejection"):
        assert_permission_matrix(
            url(tail),
            "get",
            allowed=[hr_admin],
            denied=[recruiter, hiring_manager, panel_user, outsider],
        )
    for tail in ("/rejection/preview", "/rejection/test-send"):
        assert_permission_matrix(
            url(tail),
            "post",
            allowed=[hr_admin],
            denied=[recruiter, hiring_manager, panel_user, outsider],
            data_factory=lambda u: {},
        )
    assert_permission_matrix(
        url("/rejection"),
        "put",
        allowed=[hr_admin],
        denied=[recruiter, hiring_manager, panel_user, outsider],
        data_factory=lambda u: {"subject": "S", "bodyHtml": "<p>x</p>"},
    )


def test_technical_admin_can_manage_templates(seeded, tech_admin):
    from core.testing.clients import client_for

    assert client_for(tech_admin).get(url()).status_code == 200


def test_other_company_is_denied(seeded, outsider, api):
    client = api(outsider)
    assert_other_company_denied(client, "get", url())
    assert_other_company_denied(client, "get", url("/rejection"))
    assert_other_company_denied(client, "put", url("/rejection"), {"subject": "S", "bodyHtml": "x"})


def test_list_and_detail_shapes(seeded, hr_admin, api):
    client = api(hr_admin)
    body = client.get(url()).json()
    assert [r["emailType"] for r in body["results"]] == list(CANDIDATE_TYPES)
    first = body["results"][0]
    assert set(first) == {
        "emailType",
        "label",
        "version",
        "subject",
        "customised",
        "updatedAt",
        "updatedBy",
    }
    detail = client.get(url("/interview_invitation")).json()
    assert detail["version"] == 1 and detail["bodyHtml"]
    assert any(f["key"] == "confirm_link" for f in detail["mergeFields"])
    assert detail["versions"][0]["active"] is True


def test_detail_of_an_unseeded_company_offers_the_draft_wording(company, hr_admin, api):
    detail = api(hr_admin).get(url("/rejection")).json()
    assert detail["customised"] is False and detail["version"] is None
    assert detail["bodyHtml"] == SEEDS["rejection"][1]


def test_staff_and_unknown_types_are_not_editable(seeded, hr_admin, api):
    client = api(hr_admin)
    body = {"subject": "S", "bodyHtml": "<p>x</p>"}
    assert_problem(
        client.put(url("/staff_password_reset"), body, format="json"), 409, "STATE_NOT_ALLOWED"
    )
    assert_problem(client.put(url("/nonsense"), body, format="json"), 404, "NOT_FOUND")
    assert_problem(client.get(url("/staff_new_device")), 404, "NOT_FOUND")


def test_save_through_the_api_runs_twice_safely(seeded, company, hr_admin, api):
    client = api(hr_admin)
    body = {
        "subject": "Changed {{ candidate_name }}",
        "bodyHtml": "<p>Changed</p><script>x</script>",
        "expectedVersion": 1,
    }
    key = "u17-save-1234567"
    first = client.put(url("/rejection"), body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    second = client.put(url("/rejection"), body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == 201 and second.status_code == 201
    assert second["Idempotent-Replay"] == "true"
    assert first.json() == second.json()
    assert EmailTemplate.objects.filter(company=company, email_type="rejection").count() == 2
    assert "<script" not in first.json()["bodyHtml"]
    # a stale expectedVersion with a fresh key is a 409
    stale = client.put(url("/rejection"), body, format="json")
    assert_problem(stale, 409, "STALE_WRITE")


def test_save_event_is_recorded(seeded, company, hr_admin, api):
    client = api(hr_admin)
    client.put(url("/rejection"), {"subject": "S2", "bodyHtml": "<p>x</p>"}, format="json")
    event = Event.objects.get(event_type="messaging.template.saved")
    assert event.company_id == company.id and event.payload["version"] == 2


def test_preview_endpoint_renders_sample_values_and_cleans_markup(seeded, hr_admin, api):
    resp = api(hr_admin).post(
        url("/rejection/preview"),
        {
            "subject": "Hi {{ candidate_name }}",
            "bodyHtml": "<p>{{ candidate_name }}</p><script>x</script>",
        },
        format="json",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["subject"] == "Hi Asha Verma" and "<script" not in body["bodyHtml"]
    assert body["warnings"] == [] and body["unknownVariables"] == []
    assert EmailTemplate.objects.filter(email_type="rejection").count() == 2  # nothing saved


def test_preview_endpoint_refuses_an_unknown_merge_field(seeded, hr_admin, api):
    resp = api(hr_admin).post(
        url("/rejection/preview"), {"subject": "S", "bodyHtml": "<p>{{ wat }}</p>"}, format="json"
    )
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "wat" in body["fieldErrors"]["bodyHtml"][0]


def test_preview_of_a_broken_draft_is_a_field_error(seeded, hr_admin, api):
    resp = api(hr_admin).post(
        url("/rejection/preview"), {"subject": "S", "bodyHtml": "<p>{% if %}</p>"}, format="json"
    )
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "bodyHtml" in body["fieldErrors"]


def test_preview_without_a_body_shows_the_saved_text(seeded, hr_admin, api):
    resp = api(hr_admin).post(url("/rejection/preview"), {}, format="json")
    assert resp.status_code == 200 and "Asha Verma" in resp.json()["bodyHtml"]


@pytest.fixture
def sender(company):
    return SenderAddress.objects.create(
        company=company, from_name="VDTC Careers", from_email="careers@vdtc.co.in", is_default=True
    )


def test_test_send_goes_to_the_users_own_address_through_send_email(
    seeded, company, sender, hr_admin, api, on_commit, mail_outbox
):
    with on_commit():
        resp = api(hr_admin).post(
            url("/rejection/test-send"), {"senderId": str(sender.id)}, format="json"
        )
    assert resp.status_code == 202
    row = mail_outbox.for_type("rejection")[-1]
    assert row.to == [hr_admin.email] and row.sender_id == sender.id
    assert row.triggered_by_id == hr_admin.id and row.application_id is None
    assert row.state == "sent" and "Asha Verma" in row.body_html
    assert Event.objects.filter(event_type="messaging.template.test_sent").count() == 1


def test_test_send_refuses_another_companys_sender(
    seeded, other_company, sender, hr_admin, api, make_user
):
    foreign = SenderAddress.objects.create(
        company=other_company, from_name="Vite", from_email="hr@vite.co.in"
    )
    before = OutboundMessage.objects.count()
    resp = api(hr_admin).post(
        url("/rejection/test-send"), {"senderId": str(foreign.id)}, format="json"
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert OutboundMessage.objects.count() == before


def test_test_send_needs_a_sender_and_finished_setup(seeded, company, hr_admin, api):
    assert_problem(
        api(hr_admin).post(url("/rejection/test-send"), {}, format="json"), 400, "NO_SENDER"
    )
    type(company).objects.filter(pk=company.pk).update(setup_complete=False)
    assert_problem(
        api(hr_admin).post(url("/rejection/test-send"), {}, format="json"),
        409,
        "COMPANY_SETUP_INCOMPLETE",
    )


def test_selectors_list_marks_unseeded_types(company):
    rows = selectors.list_templates(company)
    assert len(rows) == 10 and not any(r["customised"] for r in rows)
