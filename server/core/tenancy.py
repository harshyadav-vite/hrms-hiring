"""Company context (CONTRACTS section 4.5): who is acting, in which company, with which keys."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from apps.accounts.models import CompanyMembership, User
from apps.companies.models import Company
from core.errors import Forbidden, NotFound
from core.permissions import registry
from core.permissions.roles import TECHNICAL_ADMIN_ROLE


@dataclass(frozen=True)
class CompanyContext:
    company: Company
    user: User | None  # None only for a system context
    membership: CompanyMembership | None  # None for a technical admin without a membership
    roles: frozenset[str]
    perms: frozenset[str]
    department_ids: frozenset[UUID]
    is_technical_admin: bool
    source: str = "api"  # "api" | "celery" | "system" | "import" | "public"

    def has(self, key: str) -> bool:
        return key in self.perms

    @property
    def actor(self) -> User | None:
        return self.user


def system_context(company: Company, source: str = "celery") -> CompanyContext:
    """Context for background work: every key, no user (events record the source instead)."""
    return CompanyContext(
        company=company,
        user=None,
        membership=None,
        roles=frozenset({TECHNICAL_ADMIN_ROLE}),
        perms=registry.PERMISSION_KEYS,
        department_ids=frozenset(),
        is_technical_admin=False,
        source=source,
    )


def get_active_company(slug: str) -> Company:
    company = Company.objects.filter(slug=slug, status="active").first()
    if company is None:
        raise NotFound("We could not find that company.")
    return company


def build_context(user: User, company: Company, *, source: str = "api") -> CompanyContext:
    """Membership and permissions are recomputed here on every request, so a removed or changed
    membership applies at once. A non-member (not a technical admin) is refused, never switched."""
    membership = (
        CompanyMembership.objects.filter(user=user, company=company, status="active")
        .prefetch_related("departments")
        .first()
    )
    if not user.is_technical_admin and membership is None:
        raise Forbidden(
            "You do not have access to this company. Ask the administrator to add you.",
            code="COMPANY_ACCESS_DENIED",
        )
    if user.is_technical_admin:
        roles, perms = frozenset({TECHNICAL_ADMIN_ROLE}), registry.PERMISSION_KEYS
    else:
        roles, perms = registry.roles_to_permissions(membership.roles)
    department_ids = (
        frozenset(d.id for d in membership.departments.all()) if membership else frozenset()
    )
    return CompanyContext(
        company=company,
        user=user,
        membership=membership,
        roles=roles,
        perms=perms,
        department_ids=department_ids,
        is_technical_admin=user.is_technical_admin,
        source=source,
    )
