"""Route specs for the masters API (U18 sweeps). The four master lists share one set of views."""

from __future__ import annotations

from apps.masters.models import Department, EmploymentType, Location, RejectionReason
from tests.integration.route_spec import RouteSpec

REASON_PROBE = {"reason": "u18 probe"}


def _department(company):
    return Department.objects.get_or_create(
        company=company, code="AUD", defaults={"name": "Audit"}
    )[0]


def _location(company):
    return Location.objects.get_or_create(
        company=company, name="Head office", defaults={"code": "HO"}
    )[0]


def _employment_type(company):
    return EmploymentType.objects.get_or_create(company=company, name="Full-time")[0]


def _rejection_reason(company):
    return RejectionReason.objects.get_or_create(company=company, label="Not a fit")[0]


FACTORIES = {
    "departments": _department,
    "locations": _location,
    "employment-types": _employment_type,
    "rejection-reasons": _rejection_reason,
}


def object_for(kind: str, company) -> str:
    """The id of one real row of a master list in ``company`` (find or create)."""
    return str(FACTORIES[kind](company).pk)


def _kind_specs(kind: str) -> list[RouteSpec]:
    base = f"masters:{kind}"

    def by_id(company, _kind=kind) -> dict:
        return {"id": object_for(_kind, company)}

    return [
        RouteSpec(base, ("GET",), access="permission", permission="masters.view"),
        RouteSpec(base, ("POST",), access="permission", permission="masters.manage"),
        RouteSpec(f"{base}-export", ("GET",), access="permission", permission="masters.view"),
        RouteSpec(
            f"{base}-bulk-deactivate", ("POST",), access="permission", permission="masters.manage"
        ),
        RouteSpec(
            f"{base}-bulk-activate", ("POST",), access="permission", permission="masters.manage"
        ),
        RouteSpec(
            f"{base}-detail",
            ("GET",),
            access="permission",
            permission="masters.view",
            url_kwargs=by_id,
            object_scoped=True,
        ),
        RouteSpec(
            f"{base}-detail",
            ("PATCH",),
            access="permission",
            permission="masters.manage",
            url_kwargs=by_id,
            object_scoped=True,
        ),
        RouteSpec(
            f"{base}-deactivate",
            ("POST",),
            access="permission",
            permission="masters.manage",
            url_kwargs=by_id,
            object_scoped=True,
            body=REASON_PROBE,
        ),
        RouteSpec(
            f"{base}-activate",
            ("POST",),
            access="permission",
            permission="masters.manage",
            url_kwargs=by_id,
            object_scoped=True,
        ),
    ]


ROUTE_SPECS: list[RouteSpec] = [spec for kind in FACTORIES for spec in _kind_specs(kind)]
