"""Company profile, branding, allowed domains and allowed origins (C1)."""

from __future__ import annotations

from django.db import IntegrityError, transaction

from apps.companies import validators
from apps.companies.models import Company
from apps.companies.services.setup import recompute_setup
from core.base_models import check_unchanged, diff_changed, snapshot
from core.errors import ValidationFailed
from core.events import record_event
from core.middleware import clear_public_origins_cache

PROFILE_FIELDS = ("name", "legal_name", "address", "code", "brand_tokens", "declaration_text")


def _locked(company: Company) -> Company:
    return Company.objects.select_for_update().get(pk=company.pk)


def update_settings(*, ctx, data: dict, request=None, expected_updated_at=None) -> Company:
    """Partial update of the profile. ``brand_tokens`` is merged key by key."""
    with transaction.atomic():
        company = _locked(ctx.company)
        check_unchanged(company, expected_updated_at)
        before = snapshot(company, PROFILE_FIELDS)

        if "name" in data:
            company.name = validators_text(data["name"], "name", 2, 200)
        if "legal_name" in data:
            company.legal_name = validators_text(data["legal_name"], "legalName", 0, 300)
        if "address" in data:
            company.address = validators_text(data["address"], "address", 0, 1000)
        if "declaration_text" in data:
            company.declaration_text = validators_text(
                data["declaration_text"], "declarationText", 10, 1000
            )
        if "code" in data:
            company.code = validators.normalize_code(data["code"])
        if "brand_tokens" in data:
            company.brand_tokens = validators.normalize_brand_tokens(
                company.brand_tokens, data["brand_tokens"]
            )

        after = snapshot(company, PROFILE_FIELDS)
        if before == after:
            return company  # nothing changed: no write, no event (a repeat is a no-op)
        company.updated_by = ctx.actor
        try:
            with transaction.atomic():
                company.save()
        except IntegrityError:
            raise ValidationFailed(
                "Another company already uses this code.",
                field_errors={"code": ["Another company already uses this code."]},
            ) from None
        record_event(
            event_type="companies.company.updated",
            company=company,
            subject=company,
            request=request,
            payload=diff_changed(before, after),
        )
        return company


def validators_text(value, field: str, minimum: int, maximum: int) -> str:
    text = (value or "").strip() if isinstance(value, str) else ""
    if len(text) < minimum:
        raise validators.bad(field, "This field is required." if minimum else "Invalid value.")
    if len(text) > maximum:
        raise validators.bad(field, f"Use at most {maximum} characters.")
    return text


def set_allowed_domains(*, ctx, domains, request=None, expected_updated_at=None) -> Company:
    cleaned = validators.normalize_domains(domains)
    with transaction.atomic():
        company = _locked(ctx.company)
        check_unchanged(company, expected_updated_at)
        before = list(company.allowed_email_domains)
        if before == cleaned:
            return company
        company.allowed_email_domains = cleaned
        company.updated_by = ctx.actor
        company.save()
        record_event(
            event_type="companies.allowed_domains.updated",
            company=company,
            subject=company,
            request=request,
            payload={
                "before": {"allowed_email_domains": before},
                "after": {"allowed_email_domains": cleaned},
            },
        )
        recompute_setup(company, request=request)
        return company


def set_allowed_origins(*, ctx, origins, request=None, expected_updated_at=None) -> Company:
    cleaned = validators.normalize_origins(origins)
    with transaction.atomic():
        company = _locked(ctx.company)
        check_unchanged(company, expected_updated_at)
        before = list(company.allowed_origins)
        if before == cleaned:
            return company
        company.allowed_origins = cleaned
        company.updated_by = ctx.actor
        company.save()
        record_event(
            event_type="companies.allowed_origins.updated",
            company=company,
            subject=company,
            request=request,
            payload={
                "before": {"allowed_origins": before},
                "after": {"allowed_origins": cleaned},
            },
        )
        transaction.on_commit(clear_public_origins_cache)  # AS-56: applies at once, not in 30 s
        return company
