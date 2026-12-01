"""WhatsApp settings and the template map. Saving is allowed; switching On is not.

Secrets (access token, webhook secret) are write-only: they are stored encrypted, never returned,
never logged and never put in an event payload. A blank or missing secret keeps the stored one.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from django.db import transaction

from apps.messaging.merge_fields import CANDIDATE_TYPES, TYPE_LABELS
from apps.messaging.models import WhatsAppConfig, WhatsAppTemplate
from apps.messaging.whatsapp import NO_PROVIDER
from core.base_models import check_unchanged
from core.errors import StateNotAllowed, ValidationFailed
from core.events import record_event
from core.normalize import normalize_phone

_PROVIDER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,59}$")
_TEMPLATE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
_PARAM = re.compile(r"^[A-Za-z0-9_.]{1,60}$")
MAX_PARAMS = 20


def get_config(company) -> WhatsAppConfig | None:
    return WhatsAppConfig.objects.filter(company=company).first()


def payload(company) -> dict:
    """The settings screen's data. ``accessTokenSet`` / ``webhookSecretSet`` only: no secrets."""
    config = get_config(company)
    templates = {t.email_type: t for t in WhatsAppTemplate.objects.filter(company=company)}
    return {
        "provider_name": config.provider_name if config else "",
        "api_base_url": config.api_base_url if config else "",
        "sender_number": config.sender_number if config else "",
        "access_token_set": bool(config and config.access_token),
        "webhook_secret_set": bool(config and config.webhook_secret),
        "active": False,
        "locked_reason": NO_PROVIDER,
        "templates": [
            {
                "email_type": t,
                "label": TYPE_LABELS[t],
                "provider_template": templates[t].provider_template if t in templates else "",
                "params": list(templates[t].params) if t in templates else [],
            }
            for t in CANDIDATE_TYPES
        ],
        "updated_at": config.updated_at if config else None,
    }


def _clean_settings(data: dict) -> dict:
    errors: dict[str, list[str]] = {}
    out: dict = {}
    name = (data.get("provider_name") or "").strip()
    if name and not _PROVIDER.match(name):
        errors["providerName"] = ["Use letters, digits, spaces, dots, dashes or underscores."]
    out["provider_name"] = name
    url = (data.get("api_base_url") or "").strip()
    if url:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            errors["apiBaseUrl"] = ["Enter an https address without a user name or password."]
        elif len(url) > 500:
            errors["apiBaseUrl"] = ["Use 500 characters or fewer."]
    out["api_base_url"] = url
    number = (data.get("sender_number") or "").strip()
    if number:
        try:
            number = normalize_phone(number)
        except ValidationFailed:
            errors["senderNumber"] = ["Enter a valid phone number, with the country code."]
    out["sender_number"] = number
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return out


def _clean_templates(rows: list[dict]) -> dict[str, tuple[str, list[str]]]:
    errors: dict[str, list[str]] = {}
    out: dict[str, tuple[str, list[str]]] = {}
    for index, row in enumerate(rows):
        key = f"templates.{index}"
        email_type = row.get("email_type")
        template = (row.get("provider_template") or "").strip()
        params = [str(p).strip() for p in (row.get("params") or [])]
        if email_type not in CANDIDATE_TYPES:
            errors[key] = ["Unknown email type."]
        elif email_type in out:
            errors[key] = ["This email type is listed twice."]
        elif not template and not params:
            continue  # an empty line means "no WhatsApp template for this email"
        elif not _TEMPLATE_NAME.match(template):
            errors[key] = [
                "Enter the provider's template name (letters, digits, dot, dash, underscore)."
            ]
        elif len(params) > MAX_PARAMS or not all(_PARAM.match(p) for p in params):
            errors[key] = [f"Up to {MAX_PARAMS} parameter names: letters, digits, dot, underscore."]
        else:
            out[email_type] = (template, params)
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return out


def save_config(ctx, data: dict, *, request) -> dict:
    """Save settings. ``active=true`` is refused: no provider is connected in this release."""
    if data.get("active"):
        raise StateNotAllowed(NO_PROVIDER + ". WhatsApp cannot be switched on yet.")
    values = _clean_settings(data)
    templates = _clean_templates(data["templates"]) if data.get("templates") is not None else None
    company = ctx.company
    with transaction.atomic():
        config = WhatsAppConfig.objects.select_for_update().filter(
            company=company
        ).first() or WhatsAppConfig(company=company)
        if config.pk:
            check_unchanged(config, data.get("expected_updated_at"))
        changed = [k for k, v in values.items() if getattr(config, k) != v]
        for key, value in values.items():
            setattr(config, key, value)
        secrets_changed = []
        for field in ("access_token", "webhook_secret"):
            value = data.get(field)
            if value:  # blank or missing keeps what is stored
                setattr(config, field, value)
                secrets_changed.append(field)
        config.active = False
        config.updated_by = ctx.user
        if not config.pk:
            config.created_by = ctx.user
        config.save()
        if templates is not None:
            existing = {t.email_type: t for t in WhatsAppTemplate.objects.filter(company=company)}
            for email_type, row in existing.items():
                if email_type not in templates:
                    row.delete()
            for email_type, (name, params) in templates.items():
                row = existing.get(email_type) or WhatsAppTemplate(
                    company=company, email_type=email_type, created_by=ctx.user
                )
                row.provider_template, row.params, row.updated_by = name, params, ctx.user
                row.save()
        record_event(
            event_type="messaging.whatsapp.saved",
            company=company,
            subject=config,
            request=request,
            payload={  # field names only: never a secret, never a value of one
                "changed": changed,
                "secrets_replaced": secrets_changed,
                "templates": sorted(templates) if templates is not None else None,
            },
        )
    return payload(company)
