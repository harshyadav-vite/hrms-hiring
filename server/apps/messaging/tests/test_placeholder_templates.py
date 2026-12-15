"""Company templates are HTML plus known ``{{ name }}`` placeholders, rendered in one pass."""

import pytest
from django.core.management import call_command

from apps.messaging import placeholders, templating
from apps.messaging.merge_fields import sample_context
from apps.messaging.models import EmailTemplate
from apps.messaging.registrations import guard_rendered_email
from apps.messaging.services import templates as services
from core.errors import ValidationFailed
from core.messaging import send_email
from core.models import OutboundMessage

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


# --- what a template may contain -------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        # the reviewers' probes
        'Hi {{ "{{<img src=x onerror=alert(1)>}" }}{{ "}" }}',
        'Hi {{ "<img src=x onerror=alert(1)>" }}',
        'Hi {% for a in "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" %}{% endfor %}',
        # tags, filters, attribute lookups, comments, whitespace and markup tricks
        "{% debug %}",
        "{%\ndebug%}",
        "{# {% debug %} #}",
        "{#}{% debug %}",
        "<p>{<i></i>% debug %}</p>",
        "<p>{{ candidate_name|safe }}</p>",
        "<p>{{ candidate_name|upper }}</p>",
        "<p>{{ candidate_name.__class__ }}</p>",
        "<p>{{ candidate_name }</p>",
        "<p>{{ }}</p>",
        "<p>{{ Candidate_Name }}</p>",
        "<p>{{candidate-name}}</p>",
        '<a title="{% debug %}">x</a>',
        '<a href="https://x.test/{{ nope }}">x</a>',
        "<p>}} stray</p>",
        "<p>%} stray</p>",
        "<p>{% load hrms_format i18n %}</p>",
        "<p>{% autoescape off %}x{% endautoescape %}</p>",
        "<p>{% include 'x' %}</p>",
        "<p>{% lorem 5000 w %}</p>",
    ],
)
def test_anything_but_text_and_known_placeholders_is_refused(ctx, body):
    error = refused(ctx, "Subject", body)
    assert error.field_errors["bodyHtml"][0]  # says what was wrong
    assert not EmailTemplate.objects.exists()


def test_the_refusal_names_the_offending_text(ctx):
    error = refused(ctx, "S", "<p>Dear {% debug %}</p>")
    assert "{% debug" in error.field_errors["bodyHtml"][0]


@pytest.mark.parametrize(
    "body",
    [
        "<p>{<i></i>{ candidate_name }<b></b>}</p>",  # removing markup would assemble a placeholder
        "<p>{<script>x</script>{ candidate_name }<script>y</script>}</p>",
        "<p>{{ candidate_<i></i>name }}</p>",  # split inside the name
    ],
)
def test_cleaning_cannot_assemble_a_placeholder(ctx, body):
    refused(ctx, "Subject", body)


def test_names_must_belong_to_the_email_type(ctx):
    refused(ctx, "S", "<p>{{ code }}</p>")  # a verification-code field in a rejection
    error = refused(ctx, "S", "<p>{{ nonsense }}</p>")
    assert "nonsense" in error.field_errors["bodyHtml"][0]


def test_the_subject_takes_plain_text_fields_only(ctx):
    refused(ctx, "{{ signature_html }}", "<p>x</p>", field="subject")
    refused(ctx, "{% debug %}", "<p>x</p>", field="subject")
    refused(ctx, "{<i></i>% debug %}", "<p>x</p>", field="subject")
    refused(ctx, "{<b>{ candidate_name }<b>}", "<p>x</p>", field="subject")
    refused(ctx, '{{ "x" }}', "<p>x</p>", field="subject")
    save(ctx, "Hello {{ candidate_name }}", "<p>x</p>")


def test_saved_text_is_stable_under_a_second_clean():
    from apps.messaging.sanitizer import sanitize_html

    checked = templating.check_source(
        "rejection",
        "Hi {{ candidate_name }}",
        '<p>{{ candidate_name }} <a href="{{ status_link }}">x</a></p>',
    )
    assert sanitize_html(checked.body_html, placeholders=True) == checked.body_html
    assert checked.unknown_variables == []


# --- rendering -------------------------------------------------------------------------------


def test_rendering_is_one_pass_and_never_loops():
    values = placeholders.build_values(
        "rejection", {"candidate_name": "{{ job_title }}", "job_title": "SECRET-TITLE"}
    )
    out = placeholders.render_html("<p>{{ candidate_name }}</p>", "rejection", values)
    assert out == "<p>{{ job_title }}</p>"  # the value was not substituted again
    assert placeholders.render_subject("{{ candidate_name }}", values) == "{{ job_title }}"


def test_a_value_with_braces_or_markup_stays_inert_in_the_email(company, on_commit):
    call_command("seed_email_templates", company="vdtc")
    nasty = "{{ company_name }} {% debug %} <script>alert(1)</script><img src=x onerror=alert(2)>"
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="application_received",
            to=["asha@example.org"],
            context={
                "candidate_name": nasty,
                "job_title": nasty,
                "application_number": "X-1",
                "status_link": "https://hrms.example/status/abc",
            },
        )
    assert "<script" not in row.body_html and "<img" not in row.body_html
    assert "&lt;script&gt;" in row.body_html
    assert "{{ company_name }} {% debug %}" in row.body_html  # text is text
    # only the two real uses (the opening line and the signature), none from the nasty value
    assert row.body_html.count(company.name.replace("&", "&amp;")) == 2
    assert "\n" not in row.subject


def test_a_candidate_name_that_looks_like_a_link_arrives_escaped(company, on_commit):
    call_command("seed_email_templates", company="vdtc")
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="application_received",
            to=["asha@example.org"],
            context={
                "candidate_name": '<a href="https://evil.test/login">Click here</a>',
                "job_title": "Associate",
                "application_number": "X-1",
                "status_link": "https://hrms.example/status/abc",
            },
        )
    # the name is text: its "<" is escaped and no link is made (quotes in text are written as they
    # are; the sanitiser no longer turns them into &quot;)
    assert "&lt;a href=" in row.body_html and '<a href="https://evil.test' not in row.body_html


def test_a_huge_value_is_cut_and_a_huge_output_is_refused(company):
    EmailTemplate.objects.create(
        company=company,
        email_type="rejection",
        version=1,
        subject="S",
        body_html="<p>" + "{{ candidate_name }}" * 4000 + "</p>",
    )
    cut = placeholders.build_values("rejection", {"candidate_name": "A" * 100_000})
    assert len(cut["candidate_name"]) == placeholders.VALUE_MAX
    before = OutboundMessage.objects.count()
    with pytest.raises(ValidationFailed) as caught:
        send_email(
            company_id=company.id,
            email_type="rejection",
            to=["asha@example.org"],
            context={"candidate_name": "A" * 100_000, "job_title": "x"},
        )
    assert caught.value.code == "EMAIL_TOO_LARGE"
    assert OutboundMessage.objects.count() == before


def test_the_preview_cannot_render_past_the_cap():
    checked = templating.check_source(
        "rejection", "S", "<p>" + "{{ company_name }}" * 2500 + "</p>"
    )
    with pytest.raises(ValidationFailed) as caught:
        templating.render_preview(
            "rejection",
            checked.subject,
            checked.body_html,
            {"company_name": "C" * placeholders.VALUE_MAX},
        )
    assert "bodyHtml" in caught.value.field_errors


def test_no_nested_loops_exist_to_exhaust_the_server(ctx):
    """The reviewers' DoS: loops over string literals. There are no loops any more."""
    literal = '"' + "a" * 60 + '"'
    body = "Hi " + "".join(f"{{% for v{i} in {literal} %}}" for i in range(4)) + "{% endfor %}" * 4
    refused(ctx, "S", body)


def test_code_built_fields_escape_everything_and_skip_what_is_absent():
    values = placeholders.build_values(
        "documents_reupload",
        {"items": [{"label": "<b>ID</b>", "reason": "<script>x</script>"}, "plain"]},
    )
    assert values["items_html"] == (
        "<ul><li><strong>&lt;b&gt;ID&lt;/b&gt;</strong>: &lt;script&gt;x&lt;/script&gt;</li>"
        "<li>plain</li></ul>"
    )
    invite = placeholders.build_values(
        "interview_invitation",
        {"venue": "", "meeting_link": "https://meet.example.com/a?b=1&c=<2>"},
    )
    assert "Venue" not in invite["where_html"]
    assert 'href="https://meet.example.com/a?b=1&amp;c=&lt;2&gt;"' in invite["where_html"]
    assert placeholders.build_values("interview_invitation", {})["where_html"] == ""
    cancelled = placeholders.build_values(
        "interview_changed",
        {"change_kind": "cancelled", "old_date_long": "1 Dec 2026", "old_time": "10:00 AM"},
    )
    assert "New date" not in cancelled["details_html"]
    assert "1 Dec 2026 at 10:00 AM" in cancelled["details_html"]
    moved = placeholders.build_values(
        "interview_changed",
        {
            "change_kind": "rescheduled",
            "date_long": "5 Dec 2026",
            "time": "11:00 AM",
            "venue": "HO",
        },
    )
    assert (
        "New date:</strong> 5 Dec 2026" in moved["details_html"]
        and "Venue" in moved["details_html"]
    )
    nudge = placeholders.build_values("interview_reminder", {"kind": "nudge", "job_title": "A"})
    assert nudge["reminder_subject"] == "Please confirm your interview for A"
    evening = placeholders.build_values(
        "interview_reminder",
        {"kind": "evening_before", "job_title": "A", "date_long": "1 Dec 2026"},
    )
    assert evening["reminder_subject"].startswith("Reminder: your interview for A")


def test_signature_uses_the_sender_name_only_when_it_differs():
    same = placeholders.build_values("rejection", {"sender_name": "VDTC", "company_name": "VDTC"})[
        "signature_html"
    ]
    assert same == "VDTC"
    different = placeholders.build_values(
        "rejection", {"sender_name": "Careers <Team>", "company_name": "VDTC"}
    )["signature_html"]
    assert different == "Careers &lt;Team&gt;<br>VDTC"


def test_a_javascript_meeting_link_cannot_survive_the_render_guard(company, on_commit):
    call_command("seed_email_templates", company="vdtc")
    context = sample_context("interview_invitation", company_name=company.name)
    context["meeting_link"] = "javascript:alert(document.cookie)"
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="interview_invitation",
            to=["asha@example.org"],
            context=context,
        )
    assert 'href="javascript' not in row.body_html.lower()


def test_the_render_guard_cleans_candidate_emails_and_leaves_staff_emails_alone():
    _, html = guard_rendered_email(
        "rejection", "S", '<p onclick="x()">a</p><script>1</script><a href="javascript:1">l</a>'
    )
    assert html == "<p>a</p><a>l</a>"
    kept = '<a href="/c/vdtc/x">Open</a>'
    assert guard_rendered_email("staff_notification", "S", kept) == ("S", kept)
    _, braces = guard_rendered_email("rejection", "S", '{{ "<img src=x onerror=1>" }}')
    assert "<img" not in braces  # braces are plain text to the guard, never template syntax


def test_company_templates_never_touch_the_django_template_engine(company, monkeypatch, on_commit):
    from core.messaging import rendering

    call_command("seed_email_templates", company="vdtc")

    def boom(*args, **kwargs):
        raise AssertionError("the template engine was used for a company template")

    monkeypatch.setattr(rendering._engine, "from_string", boom)
    with on_commit():
        row = send_email(
            company_id=company.id,
            email_type="application_received",
            to=["asha@example.org"],
            context=sample_context("application_received", company_name=company.name),
        )
    row.refresh_from_db()
    assert row.state == "sent" and "Asha Verma" in row.body_html


def test_resend_replays_without_any_template_engine(company, on_commit, monkeypatch):
    from apps.messaging.registrations import replaying

    with on_commit():
        original = send_email(
            company_id=company.id,
            email_type="rejection",
            to=["asha@example.org"],
            context={"candidate_name": "Asha", "job_title": "Associate"},
        )
    from core.messaging import rendering

    monkeypatch.setattr(rendering._engine, "from_string", lambda *a, **k: 1 / 0)
    with replaying(company.id, "rejection"), on_commit():
        again = send_email(
            company_id=company.id,
            email_type="rejection",
            to=["asha@example.org"],
            context={
                "replay_subject": original.subject,
                "replay_body": original.body_html,
                "replay_text": original.body_text,
            },
        )
    assert again.subject == original.subject and again.body_html == original.body_html


# --- migration of stored templates ---------------------------------------------------------------


def test_the_migration_replaces_a_template_that_uses_tags_and_keeps_the_history(company):
    import importlib

    migration = importlib.import_module("apps.messaging.migrations.0003_placeholder_templates")
    EmailTemplate.objects.create(
        company=company,
        email_type="documents_requested",
        version=1,
        subject="Docs {{ job_title }}",
        body_html="<ul>{% for item in items %}<li>{{ item }}</li>{% endfor %}</ul>",
    )
    EmailTemplate.objects.create(
        company=company,
        email_type="rejection",
        version=1,
        subject="Mine {{ job_title }}",
        body_html="<p>My own words, {{ candidate_name }}</p>",
    )
    from django.apps import apps

    migration.convert(apps, None)
    old = EmailTemplate.objects.get(company=company, email_type="documents_requested", version=1)
    new = EmailTemplate.objects.get(company=company, email_type="documents_requested", active=True)
    assert not old.active and new.version == 2 and "{{ items_html }}" in new.body_html
    kept = EmailTemplate.objects.get(company=company, email_type="rejection", active=True)
    assert kept.version == 1 and kept.body_html == "<p>My own words, {{ candidate_name }}</p>"
    migration.convert(apps, None)  # runs twice: nothing more to convert
    assert EmailTemplate.objects.filter(company=company).count() == 3
