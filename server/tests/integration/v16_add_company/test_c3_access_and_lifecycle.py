"""C3 (U43): who may manage companies, and what deactivation does (ADD-COMPANY-PLAN sections 4-5).

* Access: only the technical admin lists, checks, creates, deactivates or reactivates. HR admin,
  recruiter, hiring manager, panel member and an outsider are refused, and a refused request changes
  nothing (no company row, no event).
* Lifecycle, on a live Demo Co (set up, with a published job): deactivate is refused while the job is
  published and the job is listed; once the job is closed it succeeds. Then the company leaves the
  switcher, its routes and its careers page answer 404, and a candidate's status link stays readable.
  Reactivate brings everything back; the slug stays reserved while inactive and after.
"""

from __future__ import annotations

import pytest

from apps.applications.pipeline import build_full_pipeline
from apps.companies.models import Company
from apps.jobs.models import JobPost
from core.models import Event
from core.testing.asserts import assert_problem
from tests.integration.v16_add_company.helpers import (
    ADMIN,
    DEMO,
    REASON,
    base,
    company_payload,
    ok,
    publish_live_job,
    setup_checklist,
    status_token,
    trusted_browser,
)

pytestmark = pytest.mark.django_db


def _state():
    return sorted(Company.objects.values_list("slug", "status")), Event.objects.count()


def _close(api, hr, job_id):
    return ok(api(hr).post(f"{base(DEMO['slug'])}/jobs/{job_id}/close", {}, format="json"))


@pytest.fixture
def live_demo(api, tech_admin, demo, demo_hr, make_user):
    """Demo Co, set up by the technical admin, with one published job."""
    setup_checklist(api(tech_admin), DEMO["slug"])
    job_id, _recruiter = publish_live_job(api, demo, demo_hr, make_user)
    return {"job_id": job_id}


@pytest.fixture
def refused_users(outsider, hr_admin, recruiter, hiring_manager, panel_user):
    return [hr_admin, recruiter, hiring_manager, panel_user, outsider]


# --- access (BFLA) ----------------------------------------------------------------------------------


def test_only_the_technical_admin_lists_and_checks(api, tech_admin, refused_users, vdtc):
    for user in refused_users:
        before = _state()
        assert_problem(api(user).get(ADMIN), 403, "FORBIDDEN")
        assert_problem(api(user).get(f"{ADMIN}/check?slug=demo-co"), 403, "FORBIDDEN")
        assert _state() == before
    assert ok(api(tech_admin).get(ADMIN))["results"]
    assert ok(api(tech_admin).get(f"{ADMIN}/check?slug=demo-co"))["slug"]["available"] is True


def test_only_the_technical_admin_creates_and_a_refused_create_changes_nothing(
    api, tech_admin, refused_users, vdtc
):
    body = company_payload("nope-co", "NOPECO", "Nope Co")
    for user in refused_users:
        before = _state()
        assert_problem(api(user).post(ADMIN, body), 403, "FORBIDDEN")
        assert _state() == before
    assert not Company.objects.filter(slug="nope-co").exists()
    ok(api(tech_admin).post(ADMIN, body), 201)
    assert Company.objects.filter(slug="nope-co").exists()


def test_only_the_technical_admin_deactivates_and_reactivates(
    api, tech_admin, refused_users, third
):
    for user in refused_users:
        before = _state()
        assert_problem(api(user).post(f"{ADMIN}/{third.pk}/deactivate", REASON), 403, "FORBIDDEN")
        assert _state() == before
    ok(api(tech_admin).post(f"{ADMIN}/{third.pk}/deactivate", REASON))
    third.refresh_from_db()
    assert third.status == "inactive"
    for user in refused_users:
        before = _state()
        assert_problem(api(user).post(f"{ADMIN}/{third.pk}/reactivate", {}), 403, "FORBIDDEN")
        assert _state() == before
    ok(api(tech_admin).post(f"{ADMIN}/{third.pk}/reactivate", {}))


def test_anonymous_callers_get_401_on_the_admin_routes(anon_api, third):
    assert anon_api.get(ADMIN).status_code == 401
    assert anon_api.post(ADMIN, company_payload("anon-co", "ANONCO", "Anon")).status_code == 401
    assert anon_api.post(f"{ADMIN}/{third.pk}/deactivate", REASON).status_code == 401


# --- lifecycle --------------------------------------------------------------------------------------


def test_deactivate_is_refused_while_a_job_is_published_and_the_job_is_listed(
    api, tech_admin, demo, live_demo
):
    before = _state()
    resp = api(tech_admin).post(f"{ADMIN}/{demo.pk}/deactivate", REASON)
    assert_problem(resp, 409, "COMPANY_HAS_PUBLISHED_JOBS")
    assert resp.json()["fieldErrors"]["jobs"], "the published job must be listed"
    demo.refresh_from_db()
    assert demo.status == "active"
    assert _state() == before


def test_closing_the_job_lets_the_deactivation_through(api, tech_admin, demo, demo_hr, live_demo):
    _close(api, demo_hr, live_demo["job_id"])
    body = ok(api(tech_admin).post(f"{ADMIN}/{demo.pk}/deactivate", REASON))
    assert body["status"] == "inactive"
    assert JobPost.objects.get(pk=live_demo["job_id"]).state == "closed"


def test_inactive_company_leaves_the_switcher_and_its_routes_and_careers_answer_404(
    api, anon_api, tech_admin, demo, demo_hr, live_demo
):
    _close(api, demo_hr, live_demo["job_id"])
    ok(api(tech_admin).post(f"{ADMIN}/{demo.pk}/deactivate", REASON))

    for user in (demo_hr, tech_admin):
        slugs = {c["slug"] for c in ok(api(user).get("/api/v1/me"))["companies"]}
        assert DEMO["slug"] not in slugs, user.email
        assert_problem(api(user).get(f"{base(DEMO['slug'])}/masters/departments"), 404, "NOT_FOUND")
        assert_problem(api(user).get(f"{base(DEMO['slug'])}/settings"), 404, "NOT_FOUND")
    careers = f"/api/v1/public/companies/{DEMO['slug']}"
    assert_problem(anon_api.get(careers), 404, "NOT_FOUND")
    assert_problem(anon_api.get(f"{careers}/jobs"), 404, "NOT_FOUND")
    # Members keep their memberships; the admin area still lists it, as inactive.
    rows = {r["slug"]: r for r in ok(api(tech_admin).get(ADMIN))["results"]}
    assert rows[DEMO["slug"]]["status"] == "inactive"


def test_a_candidates_status_link_stays_readable_after_deactivation(
    api, anon_api, tech_admin, demo, demo_hr, live_demo
):
    _close(api, demo_hr, live_demo["job_id"])

    p = build_full_pipeline("offer", company=demo)
    JobPost.objects.filter(pk=p.job.pk).update(state="closed")  # its own job must not block
    url = f"/api/v1/public/applications/{status_token(p.application)}"
    assert trusted_browser(anon_api, p.candidate).get(url).status_code == 200

    ok(api(tech_admin).post(f"{ADMIN}/{demo.pk}/deactivate", REASON))
    resp = trusted_browser(anon_api, p.candidate).get(url)
    assert resp.status_code == 200, resp.content[:300]


def test_reactivate_brings_the_company_back_and_the_slug_stays_reserved(
    api, anon_api, tech_admin, demo, demo_hr, live_demo
):
    _close(api, demo_hr, live_demo["job_id"])
    ok(api(tech_admin).post(f"{ADMIN}/{demo.pk}/deactivate", REASON))

    # Reserved while inactive: the check says taken, and a create with the slug is a conflict.
    check = ok(api(tech_admin).get(f"{ADMIN}/check?slug=demo-co"))["slug"]
    assert check["available"] is False and check["reason"] == "taken"
    clash = api(tech_admin).post(ADMIN, company_payload(DEMO["slug"], "DEMO2", "Demo Again"))
    assert clash.status_code == 409, clash.content

    ok(api(tech_admin).post(f"{ADMIN}/{demo.pk}/reactivate", {}))
    slugs = {c["slug"] for c in ok(api(demo_hr).get("/api/v1/me"))["companies"]}
    assert DEMO["slug"] in slugs
    ok(api(demo_hr).get(f"{base(DEMO['slug'])}/masters/departments"))
    ok(anon_api.get(f"/api/v1/public/companies/{DEMO['slug']}"))
    demo.refresh_from_db()
    assert demo.status == "active"
    # Reserved after reactivation too: the company itself holds the slug.
    again = ok(api(tech_admin).get(f"{ADMIN}/check?slug=demo-co"))["slug"]
    assert again["available"] is False


# --- create race (AS-282) ---------------------------------------------------------------------------


def test_a_lost_company_row_race_is_the_friendly_conflict(api, tech_admin, monkeypatch):
    """Two admins pass the free check and insert the same slug: the company row's unique constraint
    decides, and the answer is the friendly 409 CONFLICT naming the field (not a 500)."""
    from apps.companies.services import create_company as create_svc

    Company.objects.create(name="Racer", slug=DEMO["slug"], code="RACER")
    real = create_svc._taken
    calls = {"n": 0}

    def blind_first_time(slug, code):
        calls["n"] += 1
        return None if calls["n"] == 1 else real(slug, code)

    monkeypatch.setattr(create_svc, "_taken", blind_first_time)
    resp = api(tech_admin).post(ADMIN, company_payload(DEMO["slug"], DEMO["code"], DEMO["name"]))
    assert_problem(resp, 409, "CONFLICT")
    assert Company.objects.filter(slug=DEMO["slug"]).count() == 1


def test_a_unique_violation_after_the_company_row_is_concurrent_change(
    api, tech_admin, monkeypatch
):
    """A unique violation in a later step (here first people) is a lost race: 409 CONCURRENT_CHANGE,
    everything rolled back, no company left behind (AS-282)."""
    import psycopg
    from django.db import IntegrityError

    from apps.companies.services import create_company as create_svc

    def lost_race(*args, **kwargs):
        raise IntegrityError("duplicate key") from psycopg.errors.UniqueViolation("duplicate key")

    monkeypatch.setattr(create_svc, "add_first_people", lost_race)
    resp = api(tech_admin).post(ADMIN, company_payload(DEMO["slug"], DEMO["code"], DEMO["name"]))
    assert_problem(resp, 409, "CONCURRENT_CHANGE")
    assert not Company.objects.filter(slug=DEMO["slug"]).exists()
