"""Route specs for the masters API (U18 sweeps). The four master lists share one set of views."""

from __future__ import annotations

from apps.masters.models import (
    AnswerList,
    AnswerListItem,
    Department,
    EmploymentType,
    Location,
    Qualification,
    ReasonOption,
    RejectionReason,
    Signatory,
    Skill,
)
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


def _skill(company):
    return Skill.objects.get_or_create(company=company, name="MS Excel")[0]


def _qualification(company):
    return Qualification.objects.get_or_create(company=company, name="B.Com")[0]


def _answer_list(company):
    row = AnswerList.objects.get_or_create(company=company, name="Notice period")[0]
    AnswerListItem.objects.get_or_create(
        company=company, answer_list=row, label="Immediate", defaults={"position": 0}
    )
    return row


def _reason(company):
    return ReasonOption.objects.get_or_create(
        company=company, category="offer_decline", label="Found another job"
    )[0]


def _signatory(company):
    return Signatory.objects.get_or_create(
        company=company, name="Anita Rao", defaults={"title": "Director, HR"}
    )[0]


FACTORIES = {
    "departments": _department,
    "locations": _location,
    "employment-types": _employment_type,
    "rejection-reasons": _rejection_reason,
    "skills": _skill,
    "qualifications": _qualification,
    "answer-lists": _answer_list,
    "reasons": _reason,
    "signatories": _signatory,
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


def _extra_specs() -> list[RouteSpec]:
    def list_id(company) -> dict:
        return {"id": object_for("answer-lists", company)}

    return [
        RouteSpec(
            "masters:skills-unlisted", ("GET",), access="permission", permission="masters.view"
        ),
        RouteSpec(
            "masters:skills-bulk-create",
            ("POST",),
            access="permission",
            permission="masters.manage",
            body={"names": ["u18 probe skill"]},
        ),
        RouteSpec(
            "masters:answer-lists-items",
            ("GET",),
            access="permission",
            permission="masters.view",
            url_kwargs=list_id,
            object_scoped=True,
        ),
        RouteSpec(
            "masters:answer-lists-items",
            ("PUT",),
            access="permission",
            permission="masters.manage",
            url_kwargs=list_id,
            object_scoped=True,
            body={"items": [{"label": "Immediate"}]},
        ),
    ]


ROUTE_SPECS: list[RouteSpec] = [
    spec for kind in FACTORIES for spec in _kind_specs(kind)
] + _extra_specs()
