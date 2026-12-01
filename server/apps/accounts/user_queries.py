"""Users admin: the list query, its filters and the wire payload of one user."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from django.db.models import Prefetch, Q, QuerySet

from apps.accounts.models import CompanyMembership, User
from core.errors import ValidationFailed
from core.filters import EnumFilter, Filter, FilterSpec
from core.permissions.roles import ROLES, TECHNICAL_ADMIN_ROLE


def _split(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(",") if p.strip()][:50]


def _bad(name: str, message: str) -> ValidationFailed:
    return ValidationFailed(message, field_errors={name: [message]})


@dataclass
class CompanyFilter(Filter):
    """``company=<id or slug>,...``: users with an active membership in any of those companies."""

    def apply(self, qs: QuerySet, name: str, params) -> QuerySet:
        raw = params.get(name)
        if not raw:
            return qs
        ids, slugs = [], []
        for part in _split(raw):
            try:
                ids.append(uuid.UUID(part))
            except ValueError:
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", part):
                    raise _bad(name, "Pick values from the list.") from None
                slugs.append(part.lower())
        members = CompanyMembership.objects.filter(status="active").filter(
            Q(company_id__in=ids) | Q(company__slug__in=slugs)
        )
        return qs.filter(id__in=members.values("user_id"))


@dataclass
class RoleFilter(Filter):
    """``role=hr_admin,recruiter`` (or ``technical_admin``): users holding any of those roles."""

    def apply(self, qs: QuerySet, name: str, params) -> QuerySet:
        raw = params.get(name)
        if not raw:
            return qs
        wanted = _split(raw)
        unknown = [r for r in wanted if r not in (*ROLES, TECHNICAL_ADMIN_ROLE)]
        if unknown:
            raise _bad(name, "Choose from the available roles.")
        condition = Q()
        roles = [r for r in wanted if r in ROLES]
        if roles:
            members = CompanyMembership.objects.filter(status="active", roles__overlap=roles)
            condition |= Q(id__in=members.values("user_id"))
        if TECHNICAL_ADMIN_ROLE in wanted:
            condition |= Q(is_technical_admin=True)
        return qs.filter(condition)


FILTER_SPEC = FilterSpec(
    fields={
        "status": EnumFilter("status", choices=("active", "inactive")),
        "company": CompanyFilter("id"),
        "role": RoleFilter("id"),
        # The grid names a filter after its column, so the plural column keys work as well.
        "companies": CompanyFilter("id"),
        "roles": RoleFilter("id"),
    },
    search=["full_name", "email", "employee_id"],
    sort={
        "name": "full_name",
        "fullName": "full_name",
        "lastLoginAt": "last_login_at",
        "email": "email",
        "employeeId": "employee_id",
        "status": "status",
        "lastLogin": "last_login_at",
        "created": "created_at",
    },
    default_sort="name",
)


def users_queryset() -> QuerySet:
    active = (
        CompanyMembership.objects.filter(status="active", company__status="active")
        .select_related("company")
        .prefetch_related("departments")
        .order_by("-is_default", "company__name")
    )
    return User.objects.all().prefetch_related(
        Prefetch("memberships", queryset=active, to_attr="active_memberships")
    )


def _company_item(m: CompanyMembership) -> dict:
    departments = sorted(m.departments.all(), key=lambda d: d.name)
    return {
        "slug": m.company.slug,
        "code": m.company.code,
        "name": m.company.name,
        "roles": sorted(m.roles),
        "department_ids": [str(d.id) for d in departments],
        "departments": [{"id": str(d.id), "name": d.name, "code": d.code} for d in departments],
        "is_default": m.is_default,
    }


def user_payload(user: User) -> dict:
    """Wire shape of one user. Never includes a password, hash or token."""
    memberships = getattr(user, "active_memberships", None)
    if memberships is None:
        memberships = list(users_queryset().get(pk=user.pk).active_memberships)
    companies = [_company_item(m) for m in memberships]
    default = next((c["slug"] for c in companies if c["is_default"]), None)
    return {
        "id": str(user.id),
        "full_name": user.full_name,
        "email": user.email,
        "employee_id": user.employee_id,
        "status": user.status,
        "is_technical_admin": user.is_technical_admin,
        "must_change_password": user.must_change_password,
        "last_login_at": user.last_login_at,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "deactivated_at": user.deactivated_at,
        "deactivation_reason": user.deactivation_reason,
        "companies": companies,
        "default_company": default,
    }


def get_user(pk) -> User | None:
    return users_queryset().filter(pk=pk).first()
