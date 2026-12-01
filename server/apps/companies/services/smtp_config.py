"""Save and Test the company's SMTP + IMAP settings (C2).

Secrets are write-only: an omitted or blank password keeps the stored one. Events list changed
field *names* only, never values.
"""

from __future__ import annotations

import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.companies.integrations import hostguard, imap, smtp
from apps.companies.models import SmtpConfig
from apps.companies.services.setup import recompute_setup
from apps.companies.validators import bad
from core.base_models import check_unchanged
from core.errors import ValidationFailed
from core.events import record_event

SECURITIES = (SmtpConfig.SECURITY_STARTTLS, SmtpConfig.SECURITY_SSL)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# Fields whose change makes an earlier Test meaningless.
CONNECTION_FIELDS = (
    "smtp_host", "smtp_port", "smtp_security", "smtp_username", "smtp_password",
    "imap_host", "imap_port", "imap_security", "imap_sent_folder", "imap_username",
    "imap_password",
)  # fmt: skip
SECRET_FIELDS = ("smtp_password", "imap_password")


def _clean_login(value, field: str) -> str:
    text = (value or "").strip()
    if len(text) > 254 or _CONTROL.search(text):
        raise bad(field, "Enter a valid login name.")
    return text


def _clean_secret(value, field: str) -> str | None:
    if value is None or value == "":
        return None  # omitted or blank = keep what is stored
    if not isinstance(value, str) or len(value) > 512 or _CONTROL.search(value):
        raise bad(field, "Enter a valid password.")
    return value


def _clean_server(block: dict, kind: str, prefix: str) -> dict:
    out: dict = {}
    try:
        out[f"{kind}_host"] = hostguard.check_host_syntax(block.get("host"))
    except hostguard.MailHostRefused as exc:
        raise bad(f"{prefix}.host", str(exc)) from None
    port = block.get("port")
    try:
        hostguard.check_port(port, kind)
    except hostguard.MailHostRefused as exc:
        raise bad(f"{prefix}.port", str(exc)) from None
    out[f"{kind}_port"] = port
    if block.get("security") not in SECURITIES:
        raise bad(f"{prefix}.security", "Choose STARTTLS or SSL.")
    out[f"{kind}_security"] = block["security"]
    out[f"{kind}_username"] = _clean_login(block.get("username"), f"{prefix}.username")
    return out


def clean_input(data: dict) -> tuple[dict, dict]:
    """``(plain values, secrets given)`` from the nested wire body."""
    smtp_block, imap_block = data["smtp"], data["imap"]
    values = {
        **_clean_server(smtp_block, "smtp", "smtp"),
        **_clean_server(imap_block, "imap", "imap"),
    }
    folder = (imap_block.get("sent_folder") or "Sent").strip()
    if not imap.FOLDER_RE.match(folder):
        raise bad("imap.sentFolder", "Use letters, digits, spaces and . _ / [ ] - only.")
    values["imap_sent_folder"] = folder
    secrets = {
        "smtp_password": _clean_secret(smtp_block.get("password"), "smtp.password"),
        "imap_password": _clean_secret(imap_block.get("password"), "imap.password"),
    }
    return values, secrets


def save_smtp_config(*, ctx, data: dict, request=None, expected_updated_at=None) -> SmtpConfig:
    values, secrets = clean_input(data)
    with transaction.atomic():
        config = SmtpConfig.objects.select_for_update().filter(company=ctx.company).first()
        creating = config is None
        if creating:
            config = SmtpConfig(company=ctx.company, created_by=ctx.actor)
        else:
            check_unchanged(config, expected_updated_at)

        changed: list[str] = []
        for name, value in values.items():
            if creating or getattr(config, name) != value:
                changed.append(name)
            setattr(config, name, value)
        for name, secret in secrets.items():
            if secret is not None and (creating or getattr(config, name) != secret):
                setattr(config, name, secret)
                changed.append(name)
        if values["smtp_username"] and not config.smtp_password:
            raise bad("smtp.password", "Enter the password for this login.")
        if values["imap_username"] and not config.imap_password:
            raise bad("imap.password", "Enter the password for this login.")
        if not changed:
            return config  # same settings again: nothing written, no event

        if any(name in CONNECTION_FIELDS for name in changed):
            config.last_test_ok = None
            config.last_tested_at = None
            config.last_test_detail = ""
            config.last_test_parts = {}
        config.updated_by = ctx.actor
        try:
            with transaction.atomic():
                config.save()
        except IntegrityError:
            raise ValidationFailed(
                "Mail settings were saved at the same time. Try again."
            ) from None
        record_event(
            event_type="companies.smtp.updated",
            company=ctx.company,
            subject=config,
            request=request,
            payload={"changed_fields": sorted(changed)},  # names only, never values
        )
        recompute_setup(ctx.company, request=request)
        return config


def _decrypted_args(config: SmtpConfig) -> dict:
    return {
        "smtp": {
            "host": config.smtp_host,
            "port": config.smtp_port,
            "security": config.smtp_security,
            "username": config.smtp_username,
            "password": config.smtp_password or "",
        },
        "imap": {
            "host": config.imap_host,
            "port": config.imap_port,
            "security": config.imap_security,
            "folder": config.imap_sent_folder,
            # a blank IMAP login means "same mailbox login as SMTP"
            "username": config.imap_username or config.smtp_username,
            "password": config.imap_password or config.smtp_password or "",
        },
    }


def run_test(*, ctx, request=None) -> dict:
    """Real round trip: SMTP connect + login + NOOP, IMAP login + select the Sent folder.

    The network calls run outside any transaction. The result is stored only if the settings were
    not changed meanwhile. Returns ``{"ok", "tested_at", "smtp": {...}, "imap": {...}}``.
    """
    config = SmtpConfig.objects.filter(company=ctx.company).first()
    if config is None:
        raise ValidationFailed(
            "Save the mail server settings before testing.", code="SMTP_NOT_CONFIGURED"
        )
    seen_version = config.updated_at
    args = _decrypted_args(config)
    smtp_ok, smtp_detail = smtp.test_smtp(**args["smtp"])
    imap_ok, imap_detail = imap.test_imap(**args["imap"])
    ok = smtp_ok and imap_ok
    now = timezone.now()
    parts = {
        "smtp": {"ok": smtp_ok, "detail": smtp_detail},
        "imap": {"ok": imap_ok, "detail": imap_detail},
    }
    with transaction.atomic():
        locked = SmtpConfig.objects.select_for_update().get(pk=config.pk)
        if locked.updated_at == seen_version:
            locked.last_test_ok, locked.last_tested_at = ok, now
            locked.last_test_detail = f"SMTP: {smtp_detail} IMAP: {imap_detail}"
            locked.last_test_parts = parts
            # no updated_at bump: a test result is not an edit
            SmtpConfig.objects.filter(pk=locked.pk).update(
                last_test_ok=ok,
                last_tested_at=now,
                last_test_detail=locked.last_test_detail,
                last_test_parts=parts,
            )
        record_event(
            event_type="companies.smtp.tested",
            company=ctx.company,
            subject=locked,
            request=request,
            payload={"ok": ok, "smtp_ok": smtp_ok, "imap_ok": imap_ok},
        )
        recompute_setup(ctx.company, request=request)
    return {"ok": ok, "tested_at": now, **parts}
