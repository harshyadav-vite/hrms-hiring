"""C1 access control, BOLA and BFLA (U31). Rows: WEB21-A01, WEB25-A01, API-1, API-5.

The exhaustive sweeps live in the earlier waves and are the main evidence:
``tests/integration/route_spec.py`` + ``tests/integration/test_route_coverage.py`` (every mounted route
has a spec), ``tests/integration/w1/test_permission_matrix.py`` (CONTRACTS 4.6 per key and role),
``tests/integration/w2/test_c3_isolation.py`` (every W2 company route as the outsider, and company B
ids under company A), ``tests/integration/w2/test_c3_permission_matrix.py``,
``tests/integration/w3/test_c3_leak_and_isolation.py`` (W3 candidate and status pages). This module adds
the cases the sweeps do not state on their own.
"""

from __future__ import annotations

import uuid

import pytest

from apps.jobs.factories import build_scoping_world

pytestmark = pytest.mark.django_db

DENIED = (403, 404)


def _ids(resp) -> set[str]:
    body = resp.json()
    rows = body["results"] if isinstance(body, dict) and "results" in body else body
    return {str(row["id"]) for row in rows}


def test_api1_bola_application_other_company(api, outsider, company, full_pipeline):
    """An outsider (hr_admin of another company) holding a real application id of company A."""
    p = full_pipeline("applied", company=company)
    url = f"/api/v1/c/{company.slug}/applications/{p.application.pk}"
    client = api(outsider)
    resp = client.get(url)
    assert resp.status_code in DENIED, resp.status_code
    assert str(p.application.pk) not in resp.content.decode()


def test_api1_bola_application_move_and_notes_other_company(api, outsider, company, full_pipeline):
    """Writes on another company's application change nothing and answer 403 or 404."""
    p = full_pipeline("applied", company=company)
    client = api(outsider)
    move = f"/api/v1/c/{company.slug}/applications/{p.application.pk}/move"
    notes = f"/api/v1/c/{company.slug}/applications/{p.application.pk}/notes"
    assert client.post(move, {"toStage": "screening"}, format="json").status_code in DENIED
    assert client.post(notes, {"body": "x"}, format="json").status_code in DENIED
    p.application.refresh_from_db()
    assert p.application.stage == "applied"


def test_api5_global_admin_routes_refuse_the_hr_admin(api, hr_admin):
    """``/users`` and ``/admin/*`` are technical-admin-only (C15/C16 and CONTRACTS 4.6)."""
    client = api(hr_admin)
    for path in (
        "/api/v1/users",
        "/api/v1/users/export",
        "/api/v1/admin/health",
        "/api/v1/admin/job-runs",
        "/api/v1/admin/failed-jobs",
        "/api/v1/admin/backups",
        "/api/v1/admin/events",
    ):
        resp = client.get(path)
        assert resp.status_code == 403, f"{path} -> {resp.status_code}"


def test_api5_technical_admin_reaches_admin_routes(api, tech_admin):
    """The technical admin holds every key, so the same routes answer 200 for it."""
    client = api(tech_admin)
    assert client.get("/api/v1/admin/health").status_code == 200
    assert client.get("/api/v1/users").status_code == 200


def test_api5_recruiter_cannot_approve_a_requisition(api, company, department, recruiter):
    """BFLA: a recruiter has no requisitions.approve key; approve answers 403 and changes nothing."""
    from apps.requisitions.factories import RequisitionFactory

    req = RequisitionFactory(company=company, department=department, state="submitted")
    url = f"/api/v1/c/{company.slug}/requisitions/{req.pk}/approve"
    resp = api(recruiter).post(url, {}, format="json")
    assert resp.status_code == 403, resp.status_code
    req.refresh_from_db()
    assert req.state == "submitted"


def test_api5_panel_member_sees_only_the_job_they_sit_on(api, company):
    """A panel member holds panel keys only on the job they sit on (CONTRACTS 5.3, U06/U12 scoping).
    Listing all jobs is refused (no jobs.view) or, if answered, shows only their own job."""
    w = build_scoping_world(company)
    client = api(w.panel_user)
    resp = client.get(f"/api/v1/c/{company.slug}/jobs")
    assert resp.status_code in DENIED or resp.status_code == 200, resp.status_code
    if resp.status_code == 200:
        ids = _ids(resp)
        assert ids <= {str(w.jp.pk)}, ids
    for other in (w.j1, w.j2, w.jn):
        detail = client.get(f"/api/v1/c/{company.slug}/jobs/{other.pk}")
        assert detail.status_code in DENIED, (other.title, detail.status_code)
    on_panel = client.get(f"/api/v1/c/{company.slug}/jobs/{w.jp.pk}")
    assert on_panel.status_code == 200, on_panel.status_code


def test_api1_hiring_manager_sees_own_department_jobs_only(api, company):
    """E05: a hiring manager sees jobs of departments they hold, plus jobs they are named on."""
    w = build_scoping_world(company)
    resp = api(w.hm).get(f"/api/v1/c/{company.slug}/jobs")
    assert resp.status_code == 200, resp.status_code
    ids = _ids(resp)
    assert str(w.j1.pk) in ids
    assert str(w.j2.pk) not in ids
    assert str(w.jp.pk) not in ids


def test_api1_unknown_object_id_is_404(api, hr_admin, company):
    """An id that does not exist is 404 and not 500."""
    url = f"/api/v1/c/{company.slug}/applications/{uuid.uuid4()}"
    assert api(hr_admin).get(url).status_code == 404


def test_api1_cors_foreign_origin_gets_no_allow_header(api, hr_admin, company):
    """CORS: a staff endpoint refuses a foreign origin (no Access-Control-Allow-Origin for it)."""
    client = api(hr_admin)
    resp = client.get(
        f"/api/v1/c/{company.slug}/jobs",
        HTTP_ORIGIN="https://evil.example.test",
    )
    assert resp.get("Access-Control-Allow-Origin") != "https://evil.example.test"


def test_api1_cors_preflight_from_foreign_origin_is_refused(anon_api, company):
    resp = anon_api.options(
        f"/api/v1/c/{company.slug}/jobs",
        HTTP_ORIGIN="https://evil.example.test",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="PATCH",
    )
    assert resp.get("Access-Control-Allow-Origin") != "https://evil.example.test"


def test_api1_status_token_of_application_a_cannot_read_application_b(anon_api, company, full_pipeline):
    """BOLA on the candidate side: the link of A never returns B's data (status pages need the token)."""
    from apps.candidates.status_links import status_link_for

    a = full_pipeline("applied", company=company)
    b = full_pipeline("applied", company=company)
    token_a = status_link_for(a.application).rsplit("/", 1)[-1]
    token_b = status_link_for(b.application).rsplit("/", 1)[-1]
    assert token_a != token_b
    resp_a = anon_api.get(f"/api/v1/public/applications/{token_a}")
    resp_b = anon_api.get(f"/api/v1/public/applications/{token_b}")
    assert b.application.number not in resp_a.content.decode()
    assert a.application.number not in resp_b.content.decode()
    assert str(b.application.pk) not in resp_a.content.decode()
