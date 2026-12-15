"""Route specs for company set-up: settings, domains, origins, mail server, senders, public logo."""

from __future__ import annotations

import uuid

from apps.companies.models import SenderAddress
from tests.integration.route_spec import RouteSpec

REASON_PROBE = {"reason": "u18 probe"}


def sender_for(company) -> dict:
    """One sender of the company (find or create). Only ids leave this function."""
    sender, _ = SenderAddress.objects.get_or_create(
        company=company,
        from_email="careers@vdtc.co.in",
        defaults={"from_name": "VDTC Careers", "last_test_ok": None},
    )
    return {"id": str(sender.pk)}


def random_company_id(_company) -> dict:
    """A company id that does not exist: the admin routes answer 404 for it, never a 5xx."""
    return {"id": str(uuid.uuid4())}


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "companies:settings", ("GET", "PATCH"), access="permission", permission="companies.manage"
    ),
    RouteSpec(
        "companies:logo", ("POST", "DELETE"), access="permission", permission="companies.manage"
    ),
    RouteSpec(
        "companies:allowed-domains",
        ("GET", "PUT"),
        access="permission",
        permission="companies.manage",
    ),
    RouteSpec(
        "companies:allowed-origins",
        ("GET", "PUT"),
        access="permission",
        permission="companies.manage",
    ),
    RouteSpec("companies:setup-status", ("GET",), access="member"),
    RouteSpec("companies:smtp", ("GET", "PUT"), access="permission", permission="senders.manage"),
    RouteSpec("companies:smtp-test", ("POST",), access="permission", permission="senders.manage"),
    RouteSpec(
        "companies:senders", ("GET", "POST"), access="permission", permission="senders.manage"
    ),
    RouteSpec("companies:sender-options", ("GET",), access="member"),
    RouteSpec(
        "companies:sender-detail",
        ("GET", "PATCH"),
        access="permission",
        permission="senders.manage",
        url_kwargs=sender_for,
        object_scoped=True,
    ),
    RouteSpec(
        "companies:sender-test",
        ("POST",),
        access="permission",
        permission="senders.manage",
        url_kwargs=sender_for,
        object_scoped=True,
    ),
    RouteSpec(
        "companies:sender-default",
        ("POST",),
        access="permission",
        permission="senders.manage",
        url_kwargs=sender_for,
        object_scoped=True,
    ),
    RouteSpec(
        "companies:sender-deactivate",
        ("POST",),
        access="permission",
        permission="senders.manage",
        url_kwargs=sender_for,
        object_scoped=True,
        body=REASON_PROBE,
    ),
    RouteSpec(
        "companies:sender-activate",
        ("POST",),
        access="permission",
        permission="senders.manage",
        url_kwargs=sender_for,
        object_scoped=True,
    ),
    RouteSpec(
        "companies:public-logo",
        ("GET",),
        access="public",
        url_kwargs=lambda company: {"slug": company.slug},
    ),
    # Admin area (global, technical admin only): all companies, add a company.
    RouteSpec(
        "companies:admin-list", ("GET", "POST"), access="permission", permission="companies.create"
    ),
    RouteSpec(
        "companies:admin-check", ("GET",), access="permission", permission="companies.create"
    ),
    RouteSpec(
        "companies:admin-deactivate",
        ("POST",),
        access="permission",
        permission="companies.create",
        url_kwargs=random_company_id,
        object_scoped=True,
        body=REASON_PROBE,
    ),
    RouteSpec(
        "companies:admin-reactivate",
        ("POST",),
        access="permission",
        permission="companies.create",
        url_kwargs=random_company_id,
        object_scoped=True,
    ),
]
