"""Route specs for messaging (U18 sweeps): templates, send log, (i) history, WhatsApp."""

from __future__ import annotations

from django.utils import timezone

from tests.integration.route_spec import RouteSpec

PROBE = {"reason": "u18 probe"}


def email_type_kwargs(company) -> dict:
    return {"email_type": "rejection"}


def message_kwargs(company) -> dict:
    """One real message of the company (find or create); only its id leaves this function."""
    from core.models import OutboundMessage

    message = OutboundMessage.objects.filter(company=company, dedupe_key="u18:route-spec").first()
    if message is None:
        message = OutboundMessage.objects.create(
            company=company,
            email_type="rejection",
            to=["probe@example.org"],
            subject="Route spec probe",
            body_html="<p>Probe</p>",
            body_hash="0" * 64,
            state=OutboundMessage.STATE_SENT,
            sent_at=timezone.now(),
            from_email="careers@vdtc.co.in",
            dedupe_key="u18:route-spec",
        )
    return {"id": str(message.pk)}


def application_kwargs(company) -> dict:
    """One real application of the company (find or create)."""
    from apps.applications.factories import ApplicationFactory
    from apps.applications.models import Application
    from apps.jobs.factories import JobPostFactory

    application = Application.objects.filter(company=company).first()
    if application is None:
        application = ApplicationFactory(
            job_post=JobPostFactory(company=company, state="published")
        )
    return {"id": str(application.pk)}


def provider_kwargs(company) -> dict:
    return {"provider": "acmewa"}


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "messaging:templates", ("GET",), access="permission", permission="email_templates.manage"
    ),
    RouteSpec(
        "messaging:template",
        ("GET", "PUT"),
        access="permission",
        permission="email_templates.manage",
        url_kwargs=email_type_kwargs,
    ),
    RouteSpec(
        "messaging:template-preview",
        ("POST",),
        access="permission",
        permission="email_templates.manage",
        url_kwargs=email_type_kwargs,
    ),
    RouteSpec(
        "messaging:template-test-send",
        ("POST",),
        access="permission",
        permission="email_templates.manage",
        url_kwargs=email_type_kwargs,
    ),
    RouteSpec("messaging:log", ("GET",), access="permission", permission="messages.log.view"),
    RouteSpec(
        "messaging:log-export", ("GET",), access="permission", permission="messages.log.view"
    ),
    RouteSpec(
        "messaging:message",
        ("GET",),
        access="permission",
        permission="messages.history.view",
        url_kwargs=message_kwargs,
        object_scoped=True,
        note="Also open to messages.log.view holders; the history key is the narrower one.",
    ),
    RouteSpec(
        "messaging:message-resend",
        ("POST",),
        access="permission",
        permission="messages.resend",
        url_kwargs=message_kwargs,
        object_scoped=True,
        body={},
    ),
    RouteSpec(
        "messaging:application-messages",
        ("GET",),
        access="permission",
        permission="messages.history.view",
        url_kwargs=application_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "messaging:summary", ("POST",), access="permission", permission="messages.history.view"
    ),
    RouteSpec(
        "messaging:whatsapp", ("GET", "PUT"), access="permission", permission="whatsapp.manage"
    ),
    RouteSpec(
        "messaging:whatsapp-webhook",
        ("POST",),
        access="signed_out",
        url_kwargs=provider_kwargs,
        note="Machine endpoint: the body's HMAC signature is the credential (401 without one).",
    ),
]
