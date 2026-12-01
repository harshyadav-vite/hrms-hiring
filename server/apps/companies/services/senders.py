"""Approved sender addresses: create, edit, default, activate/deactivate, Test (C3)."""

from __future__ import annotations

import re

import structlog
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.companies.models import Company, SenderAddress
from apps.companies.services.setup import recompute_setup
from apps.companies.validators import bad
from core.base_models import check_unchanged, diff_changed, snapshot
from core.errors import NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event
from core.messaging import send_email
from core.messaging.delivery import DeliveryRetry, deliver
from core.models import OutboundMessage

log = structlog.get_logger("hrms.mail")

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
EDIT_FIELDS = ("from_name", "from_email", "login_username")


def sender_domain_allowed(company: Company, email: str) -> bool:
    """Exact match on the company's allowed domains. In non-production the test mailbox's domain
    (``DEV_EXTRA_SENDER_DOMAINS``, J04) is also accepted; production never does."""
    domain = email.rsplit("@", 1)[-1].lower()
    if domain in {d.lower() for d in company.allowed_email_domains}:
        return True
    if not settings.IS_PROD and domain in {d.lower() for d in settings.DEV_EXTRA_SENDER_DOMAINS}:
        log.warning("companies.sender.dev_domain_exception", domain=domain)
        return True
    return False


def _clean_email(raw, company: Company) -> str:
    email = (raw or "").strip().lower()
    try:
        if not email or _CONTROL.search(email) or " " in email:
            raise DjangoValidationError("bad")
        validate_email(email)
    except DjangoValidationError:
        raise bad("fromEmail", "Enter a valid email address.") from None
    if not sender_domain_allowed(company, email):
        domains = ", ".join(company.allowed_email_domains) or "none set yet"
        raise ValidationFailed(
            f"{email} is not on an allowed domain ({domains}). Add the domain first.",
            code="SENDER_DOMAIN_NOT_ALLOWED",
            field_errors={"fromEmail": ["This domain is not in the company's allowed domains."]},
        )
    return email


def _clean_name(raw) -> str:
    name = (raw or "").strip()
    if not name or len(name) > 200 or _CONTROL.search(name):
        raise bad("fromName", "Enter the name shown as the sender, up to 200 characters.")
    return name


def _clean_login(raw) -> str:
    login = (raw or "").strip()
    if len(login) > 254 or _CONTROL.search(login):
        raise bad("loginUsername", "Enter a valid login name.")
    return login


def _clean_password(raw) -> str | None:
    if raw is None or raw == "":
        return None  # write-only: omitted or blank keeps the stored one
    if not isinstance(raw, str) or len(raw) > 512 or _CONTROL.search(raw):
        raise bad("loginPassword", "Enter a valid password.")
    return raw


def _locked(company: Company, sender_id) -> SenderAddress:
    sender = SenderAddress.objects.select_for_update().filter(company=company, pk=sender_id).first()
    if sender is None:
        raise NotFound("We could not find that sender.")
    return sender


def _event(kind: str, ctx, sender: SenderAddress, request, payload: dict | None = None) -> None:
    record_event(
        event_type=f"companies.sender.{kind}",
        company=ctx.company,
        subject=sender,
        request=request,
        payload={"from_email": sender.from_email, **(payload or {})},
    )


def create_sender(*, ctx, data: dict, request=None) -> SenderAddress:
    email = _clean_email(data.get("from_email"), ctx.company)
    name = _clean_name(data.get("from_name"))
    login = _clean_login(data.get("login_username"))
    password = _clean_password(data.get("login_password"))
    if login and password is None:
        raise bad("loginPassword", "Enter the password for this login.")
    sender = SenderAddress(
        company=ctx.company,
        from_name=name,
        from_email=email,
        login_username=login,
        login_password=password,
        created_by=ctx.actor,
    )
    try:
        with transaction.atomic():
            sender.save()
    except IntegrityError:
        raise ValidationFailed(
            "This sender address already exists.",
            field_errors={"fromEmail": ["This sender address already exists."]},
        ) from None
    _event("created", ctx, sender, request)
    recompute_setup(ctx.company, request=request)
    return sender


def update_sender(*, ctx, sender_id, data: dict, request=None, expected_updated_at=None):
    with transaction.atomic():
        sender = _locked(ctx.company, sender_id)
        check_unchanged(sender, expected_updated_at)
        before = snapshot(sender, EDIT_FIELDS)
        secret_changed = False
        default_cleared = False
        if "from_name" in data:
            sender.from_name = _clean_name(data["from_name"])
        if "from_email" in data:
            sender.from_email = _clean_email(data["from_email"], ctx.company)
        if "login_username" in data:
            sender.login_username = _clean_login(data["login_username"])
        password = _clean_password(data.get("login_password"))
        if password is not None and password != sender.login_password:
            sender.login_password = password
            secret_changed = True
        if sender.login_username and not sender.login_password:
            raise bad("loginPassword", "Enter the password for this login.")
        after = snapshot(sender, EDIT_FIELDS)
        if before == after and not secret_changed:
            return sender
        # A different address or login is a different mailbox: the old Test no longer counts.
        if (
            before["from_email"] != after["from_email"]
            or before["login_username"] != after["login_username"]
            or secret_changed
        ):
            sender.last_test_ok, sender.last_tested_at, sender.last_test_detail = None, None, ""
            if sender.is_default:  # the company must re-test and pick a default again
                sender.is_default = False
                default_cleared = True
        sender.updated_by = ctx.actor
        try:
            with transaction.atomic():
                sender.save()
        except IntegrityError:
            raise ValidationFailed(
                "This sender address already exists.",
                field_errors={"fromEmail": ["This sender address already exists."]},
            ) from None
        changed = diff_changed(before, after)
        names = sorted(changed["after"]) + (["login_password"] if secret_changed else [])
        _event(
            "updated",
            ctx,
            sender,
            request,
            {"changed_fields": names, "default_cleared": default_cleared},
        )
        recompute_setup(ctx.company, request=request)
        return sender


def set_default(*, ctx, sender_id, request=None) -> SenderAddress:
    with transaction.atomic():
        company = Company.objects.select_for_update().get(pk=ctx.company.pk)
        sender = _locked(company, sender_id)
        if sender.status != SenderAddress.STATUS_ACTIVE:
            raise StateNotAllowed("An inactive sender cannot be the default.")
        if sender.is_default:
            return sender  # already the default: running twice changes nothing
        if sender.last_test_ok is not True:
            raise ValidationFailed(
                "Run a successful Test on this sender before making it the default.",
                code="SENDER_NOT_TESTED",
            )
        SenderAddress.objects.filter(company=company, is_default=True).update(is_default=False)
        sender.is_default = True
        sender.updated_by = ctx.actor
        sender.save()
        _event("made_default", ctx, sender, request)
        recompute_setup(company, request=request)
        return sender


def deactivate(*, ctx, sender_id, reason: str = "", request=None) -> SenderAddress:
    with transaction.atomic():
        company = Company.objects.select_for_update().get(pk=ctx.company.pk)
        sender = _locked(company, sender_id)
        if sender.status != SenderAddress.STATUS_ACTIVE:
            raise StateNotAllowed("This sender is already inactive.")
        was_default = sender.is_default
        sender.status = SenderAddress.STATUS_INACTIVE
        sender.is_default = False
        sender.deactivated_at, sender.deactivated_by = timezone.now(), ctx.actor
        sender.deactivation_reason = (reason or "").strip()[:500]
        sender.updated_by = ctx.actor
        sender.save()
        _event("deactivated", ctx, sender, request, {"was_default": was_default})
        recompute_setup(company, request=request)
        return sender


def activate(*, ctx, sender_id, request=None) -> SenderAddress:
    with transaction.atomic():
        company = Company.objects.select_for_update().get(pk=ctx.company.pk)
        sender = _locked(company, sender_id)
        if sender.status == SenderAddress.STATUS_ACTIVE:
            raise StateNotAllowed("This sender is already active.")
        sender.status = SenderAddress.STATUS_ACTIVE
        sender.deactivated_at = sender.deactivated_by = None
        sender.deactivation_reason = ""
        sender.updated_by = ctx.actor
        sender.save()
        _event("activated", ctx, sender, request)
        recompute_setup(company, request=request)
        return sender


def _queue_test_message(ctx, sender, request):
    """Create the test message in its own short transaction. ``send_email`` asks for the delivery
    task on commit; this Test delivers the message itself, so that request is dropped (otherwise a
    worker would send it as well)."""
    with transaction.atomic():
        connection = transaction.get_connection()
        mark = len(getattr(connection, "run_on_commit", []))
        message = send_email(
            company_id=ctx.company.pk,
            email_type="staff_notification",
            to=[sender.from_email],
            context={
                "title": f"Test message from {ctx.company.name}",
                "body": "This test confirms that this address can send mail from HRMS.",
                "link": "",
            },
            sender_id=sender.pk,
            triggered_by=ctx.actor,
            request=request,
        )
        if hasattr(connection, "run_on_commit"):
            del connection.run_on_commit[mark:]
    return message


def run_test(*, ctx, sender_id, request=None) -> dict:
    """Send a test message from this sender through the real pipeline (outside production the
    pipeline redirects it to ``DEV_MAIL_REDIRECT_TO``, in production it goes to the sender).

    The network call happens outside any transaction: the message is created and committed, then
    delivered inline so the answer is real, then the result is recorded in a short transaction (only
    if the sender was not edited meanwhile, like the SMTP Test). A transport failure marks the row
    failed instead of leaving it queued (an admin test must not keep re-sending in the background).
    """
    sender = SenderAddress.objects.filter(company=ctx.company, pk=sender_id).first()
    if sender is None:
        raise NotFound("We could not find that sender.")
    if sender.status != SenderAddress.STATUS_ACTIVE:
        raise StateNotAllowed("Activate this sender before testing it.")
    seen_version = sender.updated_at
    message = _queue_test_message(ctx, sender, request)
    try:
        deliver(message.pk)
    except DeliveryRetry:
        OutboundMessage.objects.filter(pk=message.pk).update(state=OutboundMessage.STATE_FAILED)
    message.refresh_from_db()
    ok = message.state == OutboundMessage.STATE_SENT
    detail = (
        "Test message sent."
        + (" (Redirected to the development mailbox.)" if message.redirected_to else "")
        if ok
        else (message.error or "The test message could not be sent.")[:500]
    )
    now = timezone.now()
    with transaction.atomic():
        locked = _locked(ctx.company, sender.pk)
        saved = locked.updated_at == seen_version
        if saved:  # an edit during the Test makes its result meaningless for the new settings
            SenderAddress.objects.filter(pk=locked.pk).update(
                last_test_ok=ok, last_tested_at=now, last_test_detail=detail
            )
        _event(
            "tested",
            ctx,
            locked,
            request,
            {"ok": ok, "message_id": str(message.pk), "saved": saved},
        )
        recompute_setup(ctx.company, request=request)
    return {
        "ok": ok,
        "tested_at": now,
        "detail": detail,
        "message_id": str(message.pk),
        "redirected": bool(message.redirected_to),
        "saved": saved,
    }
