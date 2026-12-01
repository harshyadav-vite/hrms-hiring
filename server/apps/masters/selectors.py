"""Reads for the master lists. Every query is scoped to one company (CONTRACTS section 5.3)."""

from __future__ import annotations

from django.db.models import QuerySet

from apps.masters.kinds import Kind
from apps.masters.models import Department, EmploymentType, Location, RejectionReason
from core.filters import EnumFilter, FilterSpec

STATUSES = ("active", "inactive")


def filter_spec_for(kind: Kind) -> FilterSpec:
    sort = {kind.label_field: kind.label_field, "createdAt": "created_at", "status": "status"}
    if kind.has_code:
        sort["code"] = "code"
    return FilterSpec(
        fields={"status": EnumFilter("status", choices=STATUSES)},
        search=kind.search_paths,
        sort=sort,
        default_sort=kind.label_field,
    )


def scoped(kind: Kind, company) -> QuerySet:
    return kind.model.objects.filter(company=company)


def get_row(kind: Kind, company, row_id):
    from core.errors import NotFound

    obj = scoped(kind, company).filter(pk=row_id).first()
    if obj is None:
        raise NotFound("We could not find that record.")
    return obj


def to_payload(kind: Kind, obj) -> dict:
    payload = {
        "id": str(obj.pk),
        kind.label_field: getattr(obj, kind.label_field),
        "status": obj.status,
        "deactivated_at": obj.deactivated_at,
        "deactivation_reason": obj.deactivation_reason,
        "created_at": obj.created_at,
        "updated_at": obj.updated_at,
    }
    if kind.has_code:
        payload["code"] = obj.code
    return payload


# Pickers elsewhere (requisitions, jobs, imports) only offer active rows.


def active_departments(company) -> QuerySet:
    return Department.objects.filter(company=company, status="active").order_by("name")


def active_locations(company) -> QuerySet:
    return Location.objects.filter(company=company, status="active").order_by("name")


def active_employment_types(company) -> QuerySet:
    return EmploymentType.objects.filter(company=company, status="active").order_by("name")


def active_rejection_reasons(company) -> QuerySet:
    return RejectionReason.objects.filter(company=company, status="active").order_by("label")
