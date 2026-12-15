"""Deactivate and reactivate a company (U41 C4)."""

import uuid

import pytest
from django.core.cache import cache

from apps.applications.factories import ApplicationFactory
from apps.candidates import access
from apps.candidates.factories import CandidateFactory
from apps.candidates.status_links import status_link_for
from apps.companies.models import Company
from apps.jobs.factories import JobPostFactory
from core.middleware import PUBLIC_ORIGINS_CACHE_KEY, public_origins
from core.models import Event
from core.normalize import email_hash
from core.testing.asserts import assert_event, assert_permission_matrix, assert_problem
from core.testing.clients import anonymous_client

pytestmark = pytest.mark.django_db

BASE = "/api/v1/admin/companies"
REASON = {"reason": "Left the group in December"}


def off(company):
    return f"{BASE}/{company.pk}/deactivate"


def on(company):
    return f"{BASE}/{company.pk}/reactivate"


# --- who may (BFLA) and other-company safety --------------------------------------------------


def test_only_the_technical_admin_may_deactivate_or_reactivate(
    tech_admin, hr_admin, recruiter, hiring_manager, panel_user, outsider, other_company
):
    denied = [hr_admin, recruiter, hiring_manager, panel_user, outsider]
    assert_permission_matrix(
        off(other_company), "post", allowed=[], denied=denied, data_factory=lambda u: REASON
    )
    assert_permission_matrix(on(other_company), "post", allowed=[], denied=denied)
    assert Company.objects.get(pk=other_company.pk).status == "active"


def test_an_hr_admin_cannot_deactivate_their_own_company(api, hr_admin, company):
    resp = api(hr_admin).post(off(company), REASON)
    assert resp.status_code == 403
    assert Company.objects.get(pk=company.pk).status == "active"
    assert not Event.objects.filter(event_type="companies.company.deactivated").exists()


def test_the_services_refuse_a_non_technical_admin_even_without_the_view(hr_admin, company):
    from apps.companies.services.lifecycle import deactivate_company, reactivate_company
    from core.errors import Forbidden

    with pytest.raises(Forbidden):
        deactivate_company(company_id=company.pk, actor=hr_admin, reason="no")
    Company.objects.filter(pk=company.pk).update(status=Company.STATUS_INACTIVE)
    with pytest.raises(Forbidden):
        reactivate_company(company_id=company.pk, actor=hr_admin)
    assert Company.objects.get(pk=company.pk).status == Company.STATUS_INACTIVE
    assert not Event.objects.filter(event_type__startswith="companies.company.").exists()


def test_an_unknown_company_id_is_404(api, tech_admin):
    resp = api(tech_admin).post(f"{BASE}/{uuid.uuid4()}/deactivate", REASON)
    assert_problem(resp, 404, "NOT_FOUND")
    assert_problem(api(tech_admin).post(f"{BASE}/{uuid.uuid4()}/reactivate"), 404, "NOT_FOUND")


# --- deactivate ----------------------------------------------------------------------------------


def test_deactivate_records_who_when_and_why(api, tech_admin, other_company):
    resp = api(tech_admin).post(off(other_company), REASON)
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["status"] == "inactive" and body["deactivationReason"] == REASON["reason"]
    assert body["deactivatedAt"]
    company = Company.objects.get(pk=other_company.pk)
    assert company.status == "inactive" and company.deactivated_by == tech_admin
    assert company.slug == "vite"  # the slug never changes
    assert_event("companies.company.deactivated", subject=company)
    event = Event.objects.get(event_type="companies.company.deactivated")
    assert event.actor == tech_admin and event.ip
    assert event.payload["reason"] == REASON["reason"]
    assert event.payload["before"] == {"status": "active"}


def test_deactivate_runs_twice_second_is_refused_and_logged_once(api, tech_admin, other_company):
    client = api(tech_admin)
    assert client.post(off(other_company), REASON).status_code == 200
    again = client.post(off(other_company), REASON)
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert Event.objects.filter(event_type="companies.company.deactivated").count() == 1


def test_the_same_key_replays_the_answer(api, tech_admin, other_company):
    client = api(tech_admin)
    first = client.post(off(other_company), REASON, HTTP_IDEMPOTENCY_KEY="u41-deact-0001")
    second = client.post(off(other_company), REASON, HTTP_IDEMPOTENCY_KEY="u41-deact-0001")
    assert first.status_code == second.status_code == 200
    assert Event.objects.filter(event_type="companies.company.deactivated").count() == 1


@pytest.mark.parametrize("data", [{}, {"reason": ""}, {"reason": "no"}, {"reason": "x" * 501}])
def test_a_typed_reason_is_required(api, tech_admin, other_company, data):
    resp = api(tech_admin).post(off(other_company), data)
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert Company.objects.get(pk=other_company.pk).status == "active"


def test_a_published_job_blocks_and_is_listed(api, tech_admin, company):
    JobPostFactory(company=company, state="published", title="Senior Auditor")
    JobPostFactory(company=company, state="published", title="Tax Associate")
    resp = api(tech_admin).post(off(company), REASON)
    body = assert_problem(resp, 409, "COMPANY_HAS_PUBLISHED_JOBS")
    assert "Senior Auditor" in body["detail"] and "Tax Associate" in body["detail"]
    assert body["fieldErrors"]["jobs"] == ["Senior Auditor", "Tax Associate"]
    assert Company.objects.get(pk=company.pk).status == "active"
    assert not Event.objects.filter(event_type="companies.company.deactivated").exists()


def test_paused_draft_and_closed_jobs_do_not_block(api, tech_admin, company):
    for state in ("paused", "draft", "closed", "in_review", "approved"):
        JobPostFactory(company=company, state=state)
    assert api(tech_admin).post(off(company), REASON).status_code == 200


def test_another_companys_published_job_does_not_block(api, tech_admin, company, other_company):
    JobPostFactory(company=other_company, state="published")
    assert api(tech_admin).post(off(company), REASON).status_code == 200


def test_closing_the_job_unblocks(api, tech_admin, company):
    job = JobPostFactory(company=company, state="published")
    assert api(tech_admin).post(off(company), REASON).status_code == 409
    job.state = "closed"
    job.save()
    assert api(tech_admin).post(off(company), REASON).status_code == 200


# --- what inactive means -------------------------------------------------------------------------


def test_an_inactive_company_leaves_the_switcher_and_its_routes_answer_404(
    api, tech_admin, hr_admin, company, other_company
):
    api(tech_admin).post(off(company), REASON)
    for user in (hr_admin, tech_admin):
        slugs = {c["slug"] for c in api(user).get("/api/v1/me").json()["companies"]}
        assert "vdtc" not in slugs, user.email
    for user in (hr_admin, tech_admin):
        resp = api(user).get("/api/v1/c/vdtc/masters/departments")
        assert_problem(resp, 404, "NOT_FOUND")
    # Members keep their accounts and memberships.
    from apps.accounts.models import CompanyMembership

    assert CompanyMembership.objects.filter(
        user=hr_admin, company=company, status="active"
    ).exists()
    # The admin area still lists it, as inactive.
    rows = {r["slug"]: r for r in api(tech_admin).get(BASE).json()["results"]}
    assert rows["vdtc"]["status"] == "inactive"


def test_a_user_whose_default_company_is_inactive_still_signs_in_to_the_other(
    api, make_user, company, other_company, tech_admin
):
    both = make_user(company=company, roles=["hr_admin"])
    from apps.accounts.models import CompanyMembership

    CompanyMembership.objects.create(user=both, company=other_company, roles=["recruiter"])
    api(tech_admin).post(off(company), REASON)
    me = api(both).get("/api/v1/me").json()
    assert [c["slug"] for c in me["companies"]] == ["vite"]
    assert me["defaultCompany"] == "vite"


def test_the_careers_site_of_an_inactive_company_is_404(api, tech_admin, company):
    job = JobPostFactory(company=company, state="published", slug="auditor")
    anon = anonymous_client()
    assert anon.get(f"/api/v1/public/companies/vdtc/jobs/{job.slug}").status_code == 200
    job.state = "paused"
    job.save()
    api(tech_admin).post(off(company), REASON)
    for tail in ("", "/jobs", f"/jobs/{job.slug}"):
        resp = anon.get(f"/api/v1/public/companies/vdtc{tail}")
        assert_problem(resp, 404, "NOT_FOUND")
    assert_problem(anon.get("/api/v1/public/companies/vdtc/logo"), 404, "NOT_FOUND")


def test_a_candidates_status_link_stays_readable(api, tech_admin, company):
    job = JobPostFactory(company=company, state="published")
    candidate = CandidateFactory(
        email="ravi@example.test", email_hash=email_hash("ravi@example.test")
    )
    application = ApplicationFactory(job_post=job, candidate=candidate, stage="applied")
    token = status_link_for(application).rsplit("/status/", 1)[1]
    browser = anonymous_client()
    browser.cookies[access.DEVICE_COOKIE] = access.issue_device(candidate.email_hash)
    url = f"/api/v1/public/applications/{token}"
    assert browser.get(url).status_code == 200
    job.state = "closed"
    job.save()
    assert api(tech_admin).post(off(company), REASON).status_code == 200
    resp = browser.get(url)
    assert resp.status_code == 200, resp.content
    assert resp.json()["application"]["companySlug"] == "vdtc"
    # ... but the apply flow for that company's jobs is closed.
    assert_problem(
        anonymous_client().get(f"/api/v1/public/companies/vdtc/jobs/{job.slug}"), 404, "NOT_FOUND"
    )


def test_the_origins_of_an_inactive_company_leave_the_public_list(
    api, tech_admin, company, django_capture_on_commit_callbacks
):
    cache.delete(PUBLIC_ORIGINS_CACHE_KEY)
    assert "https://vdtc.co.in" in public_origins()
    with django_capture_on_commit_callbacks(execute=True):
        api(tech_admin).post(off(company), REASON)
    assert "https://vdtc.co.in" not in public_origins()
    with django_capture_on_commit_callbacks(execute=True):
        api(tech_admin).post(on(company))
    assert "https://vdtc.co.in" in public_origins()


# --- reactivate ----------------------------------------------------------------------------------


def test_reactivate_brings_everything_back(api, tech_admin, hr_admin, company):
    api(tech_admin).post(off(company), REASON)
    resp = api(tech_admin).post(on(company))
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["status"] == "active" and body["deactivatedAt"] is None
    assert body["deactivationReason"] == ""
    assert_event("companies.company.reactivated", subject=company)
    assert api(hr_admin).get("/api/v1/c/vdtc/masters/departments").status_code == 200
    assert "vdtc" in {c["slug"] for c in api(hr_admin).get("/api/v1/me").json()["companies"]}
    event = Event.objects.get(event_type="companies.company.reactivated")
    assert (
        event.payload["was_deactivated_because"] == REASON["reason"] and event.actor == tech_admin
    )


def test_reactivate_runs_twice_second_is_refused(api, tech_admin, company):
    api(tech_admin).post(off(company), REASON)
    client = api(tech_admin)
    assert client.post(on(company)).status_code == 200
    assert_problem(client.post(on(company)), 409, "STATE_NOT_ALLOWED")
    assert Event.objects.filter(event_type="companies.company.reactivated").count() == 1


def test_reactivating_an_active_company_is_refused(api, tech_admin, company):
    assert_problem(api(tech_admin).post(on(company)), 409, "STATE_NOT_ALLOWED")


def test_a_company_can_be_deactivated_again_after_reactivation(api, tech_admin, company):
    client = api(tech_admin)
    client.post(off(company), REASON)
    client.post(on(company))
    assert client.post(off(company), {"reason": "Second time round"}).status_code == 200
    assert Event.objects.filter(event_type="companies.company.deactivated").count() == 2


def test_the_slug_and_code_stay_reserved_while_inactive(api, tech_admin, company):
    api(tech_admin).post(off(company), REASON)
    body = {
        "name": "Another",
        "slug": "vdtc",
        "code": "VDTC",
        "allowedEmailDomains": [],
        "allowedOrigins": [],
    }
    resp = api(tech_admin).post(BASE, body)
    assert_problem(resp, 409, "CONFLICT")
