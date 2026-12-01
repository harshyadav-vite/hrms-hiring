"""Staff user import (E11): inserts only, global scope, technical admin only.

One row per person. A row may give one company with roles and departments; more companies are
added later on the users screen. No password is imported or exported: an imported person has an
unusable password and must change it at first sign-in, which they reach through "forgot password"
or an administrator's reset. An email or employee ID that already exists is skipped, never updated.
"""

from __future__ import annotations

import re

from django.db.models import Q

from apps.accounts.models import User
from apps.accounts.services import users
from apps.companies.models import Company
from apps.masters.models import Department
from core.errors import ValidationFailed
from core.importer import DuplicateRow, ImportColumn, ImportSpec
from core.permissions.roles import ROLES


def company_choices(ctx) -> list[tuple[str, str]]:
    return [(c.slug, c.code) for c in Company.objects.filter(status="active").order_by("code")]


def _split(value) -> list[str]:
    return [p.strip() for p in re.split(r"[;]", value or "") if p.strip()]


def _role_key(text: str) -> str:
    return re.sub(r"[\s\-]+", "_", text.strip().lower())


def natural_key(row: dict, ctx) -> tuple:
    return (row["email"], (row["employeeId"] or "").lower())


def exists(key: tuple, ctx) -> bool:
    email, employee_id = key
    return User.objects.filter(Q(email=email) | Q(employee_id__iexact=employee_id)).exists()


_FIELD_FOR = {
    "slug": "companySlug",
    "roles": "roles",
    "departmentIds": "departmentCodes",
    "department_ids": "departmentCodes",
}


def _remap(errors: dict) -> dict:
    """Company-access errors are about ``companies.0.<field>``; show them on the import columns."""
    out: dict[str, list[str]] = {}
    for key, messages in (errors or {}).items():
        last = key.rsplit(".", 1)[-1]
        out.setdefault(
            _FIELD_FOR.get(last, "isDefault" if key == "companies" else last), []
        ).extend(messages)
    return out


def commit_row(row: dict, ctx, batch) -> User:
    email, employee_id = row["email"], row["employeeId"]
    if exists((email, employee_id.lower()), ctx):
        raise DuplicateRow
    slug = row.get("companySlug")
    role_text, code_text = row.get("roles"), row.get("departmentCodes")
    companies = None
    if slug:
        roles = [_role_key(r) for r in _split(role_text)]
        codes = [c.upper() for c in _split(code_text)]
        found = {
            d.code: str(d.id)
            for d in Department.objects.filter(company__slug=slug, status="active", code__in=codes)
        }
        missing = [c for c in codes if c not in found]
        if missing:
            raise ValidationFailed(
                "Some details need attention.",
                field_errors={
                    "departmentCodes": [f"Unknown department code: {', '.join(missing)}."]
                },
            )
        companies = [
            {
                "slug": slug,
                "roles": roles,
                "department_ids": list(found.values()),
                "is_default": True if row.get("isDefault") is None else bool(row["isDefault"]),
            }
        ]
    elif role_text or code_text:
        raise ValidationFailed(
            "Some details need attention.",
            field_errors={"companySlug": ["Give the company these roles are for."]},
        )
    try:
        return users.create_user(
            full_name=row["fullName"],
            email=email,
            employee_id=employee_id,
            initial_password=None,
            companies=companies,
            actor=ctx.user,
            source="import",
            extra_event={"import_batch_id": str(batch.id)},
        )
    except ValidationFailed as exc:
        if exc.code == "VALIDATION_ERROR" and exc.field_errors:
            if set(exc.field_errors) & {"email", "employeeId"}:
                raise DuplicateRow from None
            raise ValidationFailed(exc.detail, field_errors=_remap(exc.field_errors)) from None
        raise


IMPORTS = [
    ImportSpec(
        entity="users",
        scope="global",
        permission="users.manage",
        columns=[
            ImportColumn("fullName", "Full name", "text", required=True, example="Asha Verma"),
            ImportColumn("email", "Email", "email", required=True, example="asha@vdtc.co.in"),
            ImportColumn(
                "employeeId",
                "Employee ID",
                "text",
                required=True,
                example="E-1001",
                help="Entered by hand; must be unique.",
            ),
            ImportColumn(
                "companySlug",
                "Company",
                "relation",
                choices=company_choices,
                example="VDTC",
                help="Optional. One company per row; add more later on the Users screen.",
            ),
            ImportColumn(
                "roles",
                "Roles",
                "text",
                example="recruiter; hiring_manager",
                help="Separate roles with ;  Allowed: " + ", ".join(ROLES),
            ),
            ImportColumn(
                "departmentCodes",
                "Department codes",
                "text",
                example="AUD; TAX",
                help="Separate codes with ;  They must exist in that company.",
            ),
            ImportColumn(
                "isDefault",
                "Default company",
                "boolean",
                example="Yes",
                help="Leave blank to make this the default company.",
            ),
        ],
        natural_key=natural_key,
        commit_row=commit_row,
        exists=exists,
    )
]
