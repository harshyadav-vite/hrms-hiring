"""Read side of accounts: the ``/me`` payload (CONTRACTS 8.1) and the users admin payloads."""

from __future__ import annotations

from django.conf import settings

from apps.accounts.models import CompanyMembership, User
from apps.companies.models import Company
from core.permissions import registry
from core.permissions.roles import TECHNICAL_ADMIN_ROLE

POLL_SECONDS = 60  # A03: notifications by polling


def branding_payload(company: Company) -> dict:
    tokens = company.brand_tokens or {}
    out = {k: tokens[k] for k in ("primary", "accent", "headingFont", "bodyFont") if tokens.get(k)}
    if company.logo_id:
        out["logoUrl"] = f"/api/v1/public/companies/{company.slug}/logo"
    return out


def _company_item(company: Company, membership: CompanyMembership | None, user: User) -> dict:
    if user.is_technical_admin:
        roles, perms = [TECHNICAL_ADMIN_ROLE], registry.PERMISSION_KEYS
    else:
        assert membership is not None
        role_set, perms = registry.roles_to_permissions(membership.roles)
        roles = sorted(role_set)
    departments = sorted(str(d.id) for d in membership.departments.all()) if membership else []
    return {
        "slug": company.slug,
        "code": company.code,
        "name": company.name,
        "roles": roles,
        "permissions": sorted(perms),
        "department_ids": departments,
        "setup_complete": company.setup_complete,
        "branding": branding_payload(company),
    }


def me_payload(user: User, auth=None) -> dict:
    """The signed-in user's profile and the companies they may work in.

    Company data is built only from the user's own active memberships (a technical admin gets every
    active company). ``auth`` is ``request.auth`` (its session gives the expiry times); without it
    the two expiry times are null.
    """
    memberships = {
        m.company_id: m
        for m in CompanyMembership.objects.filter(
            user=user, status="active", company__status="active"
        )
        .select_related("company")
        .prefetch_related("departments")
    }
    if user.is_technical_admin:
        companies = list(Company.objects.filter(status="active").order_by("name"))
    else:
        companies = sorted((m.company for m in memberships.values()), key=lambda c: c.name)
    items = [_company_item(c, memberships.get(c.id), user) for c in companies]
    default = next(
        (m.company.slug for m in memberships.values() if m.is_default),
        items[0]["slug"] if items else None,
    )
    session = getattr(auth, "session", None)
    return {
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "employee_id": user.employee_id,
            "is_technical_admin": user.is_technical_admin,
            "must_change_password": user.must_change_password,
        },
        "companies": items,
        "default_company": default,
        "session": {
            "access_expires_at": getattr(auth, "expires_at", None),
            "absolute_expires_at": session.absolute_expires_at if session else None,
            "idle_timeout_seconds": settings.SESSION_IDLE_MINUTES * 60,
            "idle_warning_seconds": settings.SESSION_IDLE_WARNING_SECONDS,
        },
        "poll_seconds": POLL_SECONDS,
        "environment": settings.ENVIRONMENT,
        "version": settings.APP_VERSION,
    }
