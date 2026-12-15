"""Read side of company setup. Selectors return hand-built dicts in wire shape (CONTRACTS 3).

Nothing here ever returns a secret: SMTP/IMAP/sender payloads carry ``passwordSet`` only.
"""

from __future__ import annotations

from django.conf import settings

from apps.companies.models import Company, SenderAddress, SmtpConfig
from apps.companies.services.setup import compute_status as setup_status  # noqa: F401
from apps.companies.services.setup import require_setup_complete  # noqa: F401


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


def smtp_payload(company: Company) -> dict:
    """Secrets are never returned: ``passwordSet`` says whether one is stored."""
    config = SmtpConfig.objects.filter(company=company).first()
    if config is None:
        return {
            "configured": False,
            "smtp": None,
            "imap": None,
            "last_test": None,
            "updated_at": None,
        }
    return {
        "configured": True,
        "smtp": {
            "host": config.smtp_host,
            "port": config.smtp_port,
            "security": config.smtp_security,
            "username": config.smtp_username,
            "password_set": bool(config.smtp_password),
        },
        "imap": {
            "host": config.imap_host,
            "port": config.imap_port,
            "security": config.imap_security,
            "sent_folder": config.imap_sent_folder,
            "username": config.imap_username,
            "password_set": bool(config.imap_password),
        },
        "last_test": None
        if config.last_test_ok is None
        else {
            "ok": config.last_test_ok,
            "tested_at": config.last_tested_at,
            "smtp": (config.last_test_parts or {}).get("smtp"),
            "imap": (config.last_test_parts or {}).get("imap"),
        },
        "updated_at": config.updated_at,
    }


def sender_payload(sender: SenderAddress) -> dict:
    """Admin view of one sender. The login password is never returned."""
    return {
        "id": str(sender.id),
        "from_name": sender.from_name,
        "from_email": sender.from_email,
        "login_username": sender.login_username,
        "password_set": bool(sender.login_password),
        "is_default": sender.is_default,
        "status": sender.status,
        "last_test_ok": sender.last_test_ok,
        "last_tested_at": sender.last_tested_at,
        "last_test_detail": sender.last_test_detail,
        "created_at": sender.created_at,
        "updated_at": sender.updated_at,
    }


def senders_queryset(company: Company):
    return SenderAddress.objects.filter(company=company)


def list_senders(company: Company) -> list[dict]:
    """The sender dropdown (CONTRACTS 12.1): active senders, the default first. No secrets."""
    rows = SenderAddress.objects.filter(company=company, status="active").order_by(
        "-is_default", "from_name", "from_email"
    )
    return [
        {
            "id": str(s.id),
            "from_name": s.from_name,
            "from_email": s.from_email,
            "is_default": s.is_default,
            "last_test_ok": s.last_test_ok,
        }
        for s in rows
    ]


# --- Admin area: all companies (U41, technical admin only) --------------------------------------


def admin_company_queryset():
    """Every company (any status) with its people count and published-job count.

    The counts are subqueries over the company's own rows (no raw SQL, no cross-company join).
    """
    from django.db.models import Count, IntegerField, OuterRef, Subquery
    from django.db.models.functions import Coalesce

    from apps.accounts.models import CompanyMembership
    from apps.jobs.models import JobPost

    def count_of(model, **where):
        grouped = (
            model.objects.filter(company=OuterRef("pk"), **where)
            .order_by()
            .values("company")
            .annotate(n=Count("pk"))
            .values("n")
        )
        return Coalesce(Subquery(grouped, output_field=IntegerField()), 0)

    return Company.objects.select_related("logo").annotate(
        people_count=count_of(CompanyMembership, status="active", user__status="active"),
        open_jobs=count_of(JobPost, state="published"),
    )


def admin_company_payload(company: Company) -> dict:
    """One row of the Companies screen. No secret, no mail server detail: only the three ticks."""
    status = setup_status(company)
    return {
        "id": str(company.id),
        "name": company.name,
        "legal_name": company.legal_name,
        "code": company.code,
        "slug": company.slug,
        "status": company.status,
        "setup": {
            "smtp_ok": status["smtp_ok"],
            "domains_ok": status["domains_ok"],
            "sender_ok": status["sender_ok"],
            "complete": status["complete"],
        },
        "people_count": getattr(company, "people_count", None),
        "open_jobs": getattr(company, "open_jobs", None),
        "created_at": company.created_at,
        "updated_at": company.updated_at,
        "deactivated_at": company.deactivated_at,
        "deactivation_reason": company.deactivation_reason,
        "logo_url": logo_url(company, versioned=True),
        "brand_tokens": company.brand_tokens,
        "allowed_email_domains": list(company.allowed_email_domains),
        "allowed_origins": list(company.allowed_origins),
    }
