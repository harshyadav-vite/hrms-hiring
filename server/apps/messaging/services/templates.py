"""Create, preview, seed and test-send company email templates (J01).

Saving never edits a row: it adds the next version and makes it the only active one. Only the ten
candidate types can be edited (staff emails are built-in files).
"""

from __future__ import annotations

from django.db import IntegrityError, transaction

from apps.messaging import templating
from apps.messaging.merge_fields import CANDIDATE_TYPES, TYPE_LABELS, sample_context
from apps.messaging.models import EmailTemplate
from apps.messaging.seeds import SEEDS
from core.errors import NotFound, StaleWrite, StateNotAllowed, ValidationFailed
from core.events import record_event
from core.messaging import EMAIL_TYPES, send_email
from core.ratelimit import check_or_raise

TEST_SENDS_PER_HOUR = 10


def require_editable_type(email_type: str) -> str:
    if email_type in CANDIDATE_TYPES:
        return email_type
    if email_type in EMAIL_TYPES:
        raise StateNotAllowed("Staff emails are built in and cannot be edited here.")
    raise NotFound("There is no email type with that name.")


def save_template(
    ctx, email_type: str, *, subject: str, body_html: str, expected_version: int | None, request
) -> tuple[EmailTemplate, bool]:
    """Returns (the active row, whether a new version was made). Saving the text that is already
    active makes no new version (so a retried save is harmless)."""
    require_editable_type(email_type)
    checked = templating.check_source(email_type, subject, body_html)
    company = ctx.company
    try:
        with transaction.atomic():
            rows = list(
                EmailTemplate.objects.select_for_update()
                .filter(company=company, email_type=email_type)
                .order_by("-version")
            )
            latest = rows[0] if rows else None
            current = latest.version if latest else 0
            if expected_version is not None and expected_version != current:
                raise StaleWrite(
                    "Someone else changed this template while you were editing. "
                    "Reload to see the latest version, then try again."
                )
            if latest and (latest.subject, latest.body_html) == (
                checked.subject,
                checked.body_html,
            ):
                return latest, False
            EmailTemplate.objects.filter(
                company=company, email_type=email_type, active=True
            ).update(active=False)
            row = EmailTemplate.objects.create(
                company=company,
                email_type=email_type,
                version=current + 1,
                subject=checked.subject,
                body_html=checked.body_html,
                active=True,
                created_by=ctx.user,
                updated_by=ctx.user,
            )
            record_event(
                event_type="messaging.template.saved",
                company=company,
                subject=row,
                request=request,
                payload={
                    "email_type": email_type,
                    "version": row.version,
                    "previous_version": current or None,
                    "subject": row.subject,
                    "unknown_variables": checked.unknown_variables,
                },
            )
            return row, True
    except IntegrityError:  # two saves raced to the same version: the other one won
        raise StaleWrite(
            "Someone else saved this template at the same moment. Reload and try again."
        ) from None


def preview(ctx, email_type: str, *, subject: str, body_html: str) -> dict:
    """Render a draft with sample values. Nothing is saved or sent."""
    require_editable_type(email_type)
    checked = templating.check_source(email_type, subject, body_html)
    context = sample_context(email_type, company_name=ctx.company.name)
    rendered_subject, rendered_html = templating.render_preview(
        email_type, checked.subject, checked.body_html, context
    )
    return {
        "subject": rendered_subject,
        "body_html": rendered_html,
        "unknown_variables": checked.unknown_variables,
        "warnings": [
            {
                "code": "UNKNOWN_VARIABLE",
                "variable": name,
                "message": f"'{name}' is not a merge field of this email, so it shows as empty.",
            }
            for name in checked.unknown_variables
        ],
    }


def seed_templates(company, *, request=None) -> int:
    """Version 1 of each candidate type for a company that has none yet. Never overwrites: a
    type that already has any version (the HR admin's own wording) is left alone."""
    created = 0
    with transaction.atomic():
        have = set(
            EmailTemplate.objects.filter(company=company).values_list("email_type", flat=True)
        )
        for email_type in CANDIDATE_TYPES:
            if email_type in have:
                continue
            subject, body = SEEDS[email_type]
            checked = templating.check_source(email_type, subject, body)
            EmailTemplate.objects.create(
                company=company,
                email_type=email_type,
                version=1,
                subject=checked.subject,
                body_html=checked.body_html,
                active=True,
            )
            created += 1
        if created:
            record_event(
                event_type="messaging.template.seeded",
                company=company,
                subject_type="messaging.emailtemplate",
                request=request,
                source="system" if request is None else None,
                payload={"count": created},
            )
    return created


def send_test(ctx, email_type: str, *, sender_id, request):
    """Send the saved template, with sample values, to the signed-in user's own address."""
    from apps.companies.selectors import list_senders, require_setup_complete

    require_editable_type(email_type)
    require_setup_complete(ctx.company)
    if ctx.user is not None:  # a test send is real mail: keep it from being used to flood
        check_or_raise(
            f"template-test-send:{ctx.user.pk}", limit=TEST_SENDS_PER_HOUR, window_seconds=3600
        )
    if ctx.user is None or not ctx.user.email:
        raise ValidationFailed("Your account has no email address to send the test to.")
    senders = list_senders(ctx.company)
    if not senders:
        raise ValidationFailed("This company has no active sender yet.", code="NO_SENDER")
    if sender_id is not None and str(sender_id) not in {str(s["id"]) for s in senders}:
        raise ValidationFailed(
            "Choose one of the company's active senders.",
            field_errors={"senderId": ["Choose one of the company's active senders."]},
        )
    context = sample_context(email_type, company_name=ctx.company.name)
    row = send_email(
        company_id=ctx.company.id,
        email_type=email_type,
        to=[ctx.user.email],
        context=context,
        sender_id=sender_id,
        triggered_by=ctx.user,
        request=request,
    )
    record_event(
        event_type="messaging.template.test_sent",
        company=ctx.company,
        subject=row,
        request=request,
        payload={"email_type": email_type, "label": TYPE_LABELS[email_type]},
    )
    return row
