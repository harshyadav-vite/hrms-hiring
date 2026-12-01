"""Read side of company setup. Selectors return hand-built dicts in wire shape (CONTRACTS 3).

Nothing here ever returns a secret: SMTP/IMAP/sender payloads carry ``passwordSet`` only.
"""

from __future__ import annotations

from django.conf import settings

from apps.companies.models import Company


def logo_url(company: Company, *, versioned: bool = False) -> str | None:
    if not company.logo_id:
        return None
    url = f"/api/v1/public/companies/{company.slug}/logo"
    return f"{url}?v={company.logo.sha256_id[:8]}" if versioned else url


def settings_payload(company: Company) -> dict:
    return {
        "id": str(company.id),
        "slug": company.slug,
        "name": company.name,
        "legal_name": company.legal_name,
        "code": company.code,
        "address": company.address,
        "brand_tokens": company.brand_tokens,
        "declaration_text": company.declaration_text,
        "logo_url": logo_url(company, versioned=True),
        "setup_complete": company.setup_complete,
        "updated_at": company.updated_at,
    }


def allowed_domains_payload(company: Company) -> dict:
    return {
        "domains": list(company.allowed_email_domains),
        # J04: development-only extra sender domains; always empty in production.
        "dev_exception_domains": []
        if settings.IS_PROD
        else list(settings.DEV_EXTRA_SENDER_DOMAINS),
        "updated_at": company.updated_at,
    }


def allowed_origins_payload(company: Company) -> dict:
    return {"origins": list(company.allowed_origins), "updated_at": company.updated_at}
