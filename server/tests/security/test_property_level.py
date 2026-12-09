"""C1 object property level authorization (U31). Row: API-3 (OWASP API3:2023).

Mass assignment is refused or ignored; public payloads carry no internal field; contact details are
masked and salary hidden for roles without ``applications.contact.view`` / ``salary.view``.
The per-app public leak sweeps (``tests/integration/w2/test_c1_public_leak.py``,
``tests/integration/w3/test_c3_leak_and_isolation.py``) and U30's salary sweep are the fuller evidence.
"""

from __future__ import annotations

import re

import pytest

from core.testing.asserts import assert_masked_email, assert_no_internal_fields
from tests.integration.w3.helpers import open_job

pytestmark = pytest.mark.django_db

SMUGGLED = {
    "state": "approved",
    "createdBy": "00000000-0000-0000-0000-000000000001",
    "companyId": "00000000-0000-0000-0000-000000000002",
    "number": "HIJACK-0001",
    "isTechnicalAdmin": True,
    "raisedBy": "00000000-0000-0000-0000-000000000003",
}


def _walk_keys(node, found=None):
    """Every (key, value) pair in a JSON tree."""
    found = [] if found is None else found
    if isinstance(node, dict):
        for k, v in node.items():
            found.append((k, v))
            _walk_keys(v, found)
    elif isinstance(node, list):
        for v in node:
            _walk_keys(v, found)
    return found


def test_api3_mass_assignment_on_requisition_is_ignored_or_refused(api, company, department, hr_admin):
    from apps.requisitions.factories import RequisitionFactory
    from apps.requisitions.models import Requisition

    req = RequisitionFactory(company=company, department=department, state="draft", raised_by=hr_admin)
    before = Requisition.objects.get(pk=req.pk)
    url = f"/api/v1/c/{company.slug}/requisitions/{req.pk}"
    resp = api(hr_admin).patch(url, {"roleTitle": "Auditor", **SMUGGLED}, format="json")
    assert resp.status_code in (200, 400, 422), resp.status_code
    after = Requisition.objects.get(pk=req.pk)
    assert after.state == before.state == "draft"
    assert after.number == before.number
    assert after.company_id == before.company_id
    assert after.raised_by_id == before.raised_by_id


def test_api3_mass_assignment_on_user_cannot_grant_technical_admin(api, hr_admin, make_user, company):
    """Only the technical admin may touch users at all; an HR admin's PATCH cannot set the flag."""
    target = make_user(company=company, roles=["recruiter"])
    url = f"/api/v1/users/{target.pk}"
    resp = api(hr_admin).patch(url, {"isTechnicalAdmin": True}, format="json")
    assert resp.status_code in (400, 403, 404, 405), resp.status_code
    target.refresh_from_db()
    assert target.is_technical_admin is False


def test_api3_public_job_payload_has_no_internal_fields(anon_api, company):
    job = open_job(company)
    resp = anon_api.get(f"/api/v1/public/companies/{company.slug}/jobs/{job.slug}")
    assert resp.status_code == 200, resp.status_code
    assert_no_internal_fields(resp.json())


def test_api3_public_company_and_jobs_list_have_no_internal_fields(anon_api, company):
    open_job(company)
    assert_no_internal_fields(anon_api.get(f"/api/v1/public/companies/{company.slug}").json())
    assert_no_internal_fields(anon_api.get(f"/api/v1/public/companies/{company.slug}/jobs").json())


def test_api3_hiring_manager_sees_masked_candidate_contact(api, company, full_pipeline):
    """HM holds no ``applications.contact.view``: email is masked in the list and the detail."""
    p = full_pipeline("applied", company=company)
    client = api(p.hiring_manager)
    resp = client.get(f"/api/v1/c/{company.slug}/applications")
    assert resp.status_code == 200, resp.status_code
    emails = [v for k, v in _walk_keys(resp.json()) if k in ("email", "candidateEmail")]
    assert emails, "expected at least one masked email in the list"
    for value in emails:
        assert_masked_email(value)
        assert value != p.candidate.email


def test_api3_hr_admin_sees_the_unmasked_contact(api, company, full_pipeline):
    """The positive control: contact.view holders see the real address (masking is not a blanket)."""
    p = full_pipeline("applied", company=company)
    resp = api(p.hr).get(f"/api/v1/c/{company.slug}/applications")
    assert resp.status_code == 200, resp.status_code
    values = [v for k, v in _walk_keys(resp.json()) if k in ("email", "candidateEmail")]
    assert p.candidate.email in values


def test_api3_no_salary_key_for_hiring_manager(api, company, full_pipeline):
    """Negotiated salary and compensation answers are absent for roles without salary.view."""
    p = full_pipeline("offer", company=company)
    resp = api(p.hiring_manager).get(f"/api/v1/c/{company.slug}/applications/{p.application.pk}")
    if resp.status_code != 200:
        pytest.skip(f"detail not visible to the hiring manager: {resp.status_code}")
    pattern = re.compile(r"negotiat|salary|ctc", re.I)
    leaked = [k for k, v in _walk_keys(resp.json()) if pattern.search(k) and v not in (None, "", [], {})]
    assert not leaked, f"salary-like keys with values for HM: {leaked}"


def test_api3_unknown_status_token_has_no_internal_fields(anon_api):
    """An unknown status token is refused without a body that names anything."""
    resp = anon_api.get("/api/v1/public/applications/not-a-real-token-0000000000000000")
    assert resp.status_code == 404
    assert_no_internal_fields(resp.json())

