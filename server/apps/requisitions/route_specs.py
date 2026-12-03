"""Route specs for the requisitions API (U18 sweeps).

The sweep calls each route as every role and expects "allowed" roles not to be refused (401/403).
Two rules of this app are object rules, so the probe requisitions are built to match them:

* only the raiser edits or submits a requisition: the edit/submit probe is raised by the company's
  HR admin (the hiring manager does not see that department, so gets 404, which is not a refusal);
* nobody approves or returns their own: the decision probes are raised by a separate person.
"""

from __future__ import annotations

import datetime as dt

from apps.accounts.models import CompanyMembership, User
from apps.masters.models import Department
from apps.requisitions.models import Requisition
from tests.integration.route_spec import RouteSpec

COMMENT_PROBE = {"comment": "u18 probe"}


def _raiser(company, *, hr_admin: bool) -> User:
    if hr_admin:
        membership = (
            CompanyMembership.objects.filter(
                company=company, status="active", roles__contains=["hr_admin"]
            )
            .select_related("user")
            .order_by("created_at")
            .first()
        )
        if membership is not None:
            return membership.user
    email = f"req-probe-{'hr' if hr_admin else 'raiser'}@{company.slug}.example.test"
    found = User.objects.filter(email=email).first()
    return found or User.objects.create_user(
        email, "Probe-Password-123!", full_name="Requisition probe", employee_id=f"RQ-{email[:12]}"
    )


def _requisition(company, *, state: str, hr_admin_raiser: bool) -> Requisition:
    department = Department.objects.get_or_create(
        company=company, code="RQSWEEP", defaults={"name": "Requisition sweep"}
    )[0]
    raiser = _raiser(company, hr_admin=hr_admin_raiser)
    title = f"Sweep probe {state} {'own' if hr_admin_raiser else 'other'}"
    req = Requisition.objects.filter(company=company, role_title=title).first()
    if req is None:
        req = Requisition.objects.create(
            company=company,
            department=department,
            role_title=title,
            openings=1,
            budget_min=100000,
            budget_max=200000,
            target_joining=dt.date(2030, 1, 1),
            state=state,
            number=None if state == "draft" else f"REQ-{company.code}-SWP-{state}",
            raised_by=raiser,
            decided_by=raiser if state == "approved" else None,
            decided_at=None,
        )
        if state == "approved":
            Requisition.objects.filter(pk=req.pk).update(decided_at=dt.datetime.now(dt.UTC))
    return req


def _draft_of_hr_admin(company) -> dict:
    return {"id": str(_requisition(company, state="draft", hr_admin_raiser=True).pk)}


def _submitted(company) -> dict:
    return {"id": str(_requisition(company, state="submitted", hr_admin_raiser=False).pk)}


def _approved(company) -> dict:
    return {"id": str(_requisition(company, state="approved", hr_admin_raiser=False).pk)}


def _any(company) -> dict:
    return _submitted(company)


def _spec(name, methods, permission, kwargs=None, body=None) -> RouteSpec:
    return RouteSpec(
        name,
        methods,
        access="permission",
        permission=permission,
        url_kwargs=kwargs,
        object_scoped=kwargs is not None,
        body=body,
    )


ROUTE_SPECS: list[RouteSpec] = [
    _spec("requisitions", ("GET",), "requisitions.view"),
    _spec("requisitions", ("POST",), "requisitions.create"),
    _spec("requisitions-export", ("GET",), "requisitions.view"),
    _spec("requisitions-bulk-approve", ("POST",), "requisitions.approve"),
    _spec("requisitions-bulk-return", ("POST",), "requisitions.approve", body=COMMENT_PROBE),
    _spec("requisition-detail", ("GET",), "requisitions.view", _any),
    _spec("requisition-detail", ("PATCH",), "requisitions.create", _draft_of_hr_admin),
    _spec("requisition-submit", ("POST",), "requisitions.create", _draft_of_hr_admin),
    _spec("requisition-approve", ("POST",), "requisitions.approve", _submitted),
    _spec("requisition-return", ("POST",), "requisitions.approve", _submitted, COMMENT_PROBE),
    _spec("requisition-close", ("POST",), "requisitions.approve", _approved),
    _spec("requisition-history", ("GET",), "requisitions.view", _any),
]
