"""The public careers API: listing, detail, filters, visibility, per-company CORS, no leaks."""

from __future__ import annotations

import datetime as dt
import json

import pytest
import time_machine
from django.test import override_settings
from django.utils import timezone

from apps.assessments.factories import AssessmentFactory
from apps.candidates import access
from apps.candidates.tests.conftest import SEND_URL, send_body
from apps.forms.factories import application_schema, ensure_form_version
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import (
    DepartmentFactory,
    EmploymentTypeFactory,
    LocationFactory,
    member,
)
from core.middleware import clear_public_origins_cache
from core.testing.asserts import assert_no_internal_fields, assert_problem

pytestmark = pytest.mark.django_db

ALLOWED = "https://vdtc.co.in"
OTHER_COMPANY_ORIGIN = "https://vite.co.in"


def list_url(company, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return f"/api/v1/public/companies/{company.slug}/jobs" + (f"?{query}" if query else "")


def detail_url(company, slug):
    return f"/api/v1/public/companies/{company.slug}/jobs/{slug}"


def live_job(company, **kwargs):
    kwargs.setdefault("state", "published")
    post = JobPostFactory(company=company, **kwargs)
    ensure_form_version(post)
    return post


def titles(resp):
    assert resp.status_code == 200, resp.content
    return [row["title"] for row in resp.json()["results"]]


@pytest.fixture
def staff_world(company):
    """A job with everything staff-only filled in, and the people behind it."""
    hiring_manager = member(company, ["hiring_manager"], full_name="Hema Manager")
    recruiter = member(company, ["recruiter"], full_name="Rita Recruiter")
    panelist = member(company, ["panel_member"], full_name="Pavan Panelist")
    location = LocationFactory(company=company, name="Kanpur")
    job = live_job(
        company,
        title="Senior Auditor",
        slug="senior-auditor",
        hiring_manager=hiring_manager,
        panel=[panelist],
        recruiters=[recruiter],
        locations=[location],
        salary_min=700000,
        salary_max=900000,
        show_salary=False,
        skills=["Audit", "Tally"],
        responsibilities="Lead audits.",
        requirements="CA inter.",
        description="Join the audit team in Kanpur.",
    )
    AssessmentFactory(job_post=job)
    return job, [hiring_manager, recruiter, panelist]


# --- no internal field ever leaves -----------------------------------------------------------------


def test_nothing_internal_in_list_detail_or_company(anon_api, company, staff_world):
    job, people = staff_world
    responses = [
        anon_api.get(list_url(company)),
        anon_api.get(detail_url(company, job.slug)),
        anon_api.get(f"/api/v1/public/companies/{company.slug}"),
    ]
    for resp in responses:
        assert resp.status_code == 200, resp.content
        assert_no_internal_fields(resp.json())
        text = resp.content.decode()
        for person in people:
            assert person.email not in text and person.full_name not in text
        for secret in ("700000", "900000", "400000", "600000"):  # salary and requisition budget
            assert secret not in text
        for word in ("budget", "requisition", "assessment", "answerKey", "panel", "recruiter"):
            assert word.lower() not in text.lower().replace("recruitment", "")


def test_detail_lists_exactly_the_documented_fields(anon_api, company, staff_world):
    job, _ = staff_world
    body = anon_api.get(detail_url(company, job.slug)).json()
    assert set(body) == {
        "id", "slug", "title", "department", "locations", "employmentType", "experience",
        "openings", "salaryRange", "summary", "publishedAt", "closingAt", "acceptingApplications",
        "jobUrl", "description", "responsibilities", "requirements", "skills", "company",
        "applyUrl", "notAcceptingMessage", "formSchema", "formVersionId", "formToken",
    }  # fmt: skip
    assert set(body["company"]) == {"slug", "name", "branding", "careersUrl"}
    assert set(body["company"]["branding"]) == {
        "primary", "accent", "headingFont", "bodyFont", "logoUrl",
    }  # fmt: skip
    assert body["title"] == "Senior Auditor" and body["skills"] == ["Audit", "Tally"]
    assert body["locations"][0]["name"] == "Kanpur"
    assert body["experience"] == {"min": {"years": 0, "months": 0}, "max": None}
    assert body["applyUrl"].endswith("/careers/vdtc/jobs/senior-auditor/apply")
    assert body["acceptingApplications"] is True and body["notAcceptingMessage"] is None


def test_list_items_do_not_carry_the_job_text_or_the_form(anon_api, company, staff_world):
    body = anon_api.get(list_url(company)).json()
    row = body["results"][0]
    assert "description" not in row and "formSchema" not in row and "formToken" not in row
    assert row["summary"] == "Join the audit team in Kanpur."
    assert set(body) == {"results", "nextCursor", "prevCursor", "count", "facets"}


def test_responses_are_never_cached(anon_api, company, staff_world):
    job, _ = staff_world
    for url in (list_url(company), detail_url(company, job.slug)):
        assert anon_api.get(url)["Cache-Control"] == "no-store"


# --- salary ----------------------------------------------------------------------------------------


def test_salary_is_hidden_unless_the_job_shows_it(anon_api, company, staff_world):
    job, _ = staff_world
    assert anon_api.get(detail_url(company, job.slug)).json()["salaryRange"] is None
    assert anon_api.get(list_url(company)).json()["results"][0]["salaryRange"] is None
    job.show_salary = True
    job.save()
    expected = {"min": 700000, "max": 900000, "period": "per_annum"}
    assert anon_api.get(detail_url(company, job.slug)).json()["salaryRange"] == expected
    assert anon_api.get(list_url(company)).json()["results"][0]["salaryRange"] == expected


def test_a_shown_salary_with_one_end_only(anon_api, company):
    job = live_job(company, salary_min=500000, salary_max=None, show_salary=True)
    assert anon_api.get(detail_url(company, job.slug)).json()["salaryRange"] == {
        "min": 500000, "max": None, "period": "per_annum",
    }  # fmt: skip


# --- form, tokens ----------------------------------------------------------------------------------


def test_detail_carries_the_published_form_and_a_signed_form_token(anon_api, company):
    schema = application_schema(
        [{"id": "q_snake_case", "type": "short_text", "label": "Notice period", "pii": "none"}]
    )
    job = JobPostFactory(company=company, state="published")
    version = ensure_form_version(job, schema=schema)
    body = anon_api.get(detail_url(company, job.slug)).json()
    assert body["formSchema"] == schema, "the schema travels verbatim"
    assert body["formVersionId"] == str(version.id)
    token = access.read_form_token(body["formToken"])
    assert token.job_id == job.id
    # a form token is not an apply token, and the other way round
    assert access.read_form_token(access.issue_apply_token("x", job.id)) is None


def test_the_latest_form_version_is_served(anon_api, company):
    from apps.forms.models import FormVersion

    job = live_job(company)
    newer = FormVersion.objects.create(
        form=job.form, version_no=2, schema=application_schema(), used=False
    )
    assert anon_api.get(detail_url(company, job.slug)).json()["formVersionId"] == str(newer.id)


def test_a_job_without_a_form_still_shows(anon_api, company):
    job = JobPostFactory(company=company, state="published")
    body = anon_api.get(detail_url(company, job.slug)).json()
    assert body["formSchema"] is None and body["formVersionId"] is None
    assert body["acceptingApplications"] is True


# --- visibility, state, company --------------------------------------------------------------------


def test_only_published_public_jobs_are_listed(anon_api, company):
    live_job(company, title="Public one", slug="public-one")
    live_job(company, title="Link only", slug="link-only", visibility="link_only")
    live_job(company, title="Internal", slug="internal-job", visibility="internal")
    live_job(company, title="Paused", slug="paused-job", state="paused")
    live_job(company, title="Closed", slug="closed-job", state="closed")
    live_job(company, title="Draft", slug="draft-job", state="draft")
    live_job(company, title="Review", slug="review-job", state="in_review")
    assert titles(anon_api.get(list_url(company))) == ["Public one"]
    assert anon_api.get(list_url(company)).json()["count"] == 1


def test_link_only_and_internal_jobs_are_reachable_by_their_link(anon_api, company):
    live_job(company, slug="link-only", visibility="link_only")
    live_job(company, slug="internal-job", visibility="internal")
    for slug in ("link-only", "internal-job"):
        resp = anon_api.get(detail_url(company, slug))
        assert resp.status_code == 200 and resp.json()["acceptingApplications"] is True
        assert "visibility" not in resp.json()


def test_internal_jobs_are_listed_only_for_signed_in_staff_of_the_company(
    anon_api, api, company, other_company, hr_admin, outsider
):
    live_job(company, title="Public one", slug="public-one")
    live_job(company, title="Staff only", slug="staff-only", visibility="internal")
    assert titles(anon_api.get(list_url(company))) == ["Public one"]
    assert set(titles(api(hr_admin).get(list_url(company)))) == {"Public one", "Staff only"}
    # a member of the other company, a garbage token and a revoked session do not count
    assert titles(api(outsider).get(list_url(company))) == ["Public one"]
    anon_api.credentials(HTTP_AUTHORIZATION="Bearer not-a-token")
    assert titles(anon_api.get(list_url(company))) == ["Public one"]
    client = api(hr_admin)
    client.session_obj.revoked_at = timezone.now()
    client.session_obj.save()
    assert titles(client.get(list_url(company))) == ["Public one"]


def test_technical_admin_sees_internal_jobs(api, company, tech_admin):
    live_job(company, title="Staff only", slug="staff-only", visibility="internal")
    assert titles(api(tech_admin).get(list_url(company))) == ["Staff only"]


@pytest.mark.parametrize("state", ["paused", "closed"])
def test_a_job_not_accepting_shows_the_page_without_the_form(anon_api, company, state):
    job = live_job(company, state=state)
    body = anon_api.get(detail_url(company, job.slug)).json()
    assert body["acceptingApplications"] is False
    assert body["notAcceptingMessage"] == "This job is not accepting applications."
    assert body["formSchema"] is None and body["formToken"] is None
    assert_no_internal_fields(body)


def test_a_job_past_its_closing_time_is_not_listed_and_not_accepting(anon_api, company):
    job = live_job(company, closing_at=timezone.now() - dt.timedelta(minutes=5))
    assert titles(anon_api.get(list_url(company))) == []
    assert anon_api.get(detail_url(company, job.slug)).json()["acceptingApplications"] is False


def test_a_job_sent_back_to_review_after_publishing_is_not_accepting(anon_api, company):
    job = live_job(company, state="in_review", published_at=timezone.now())
    body = anon_api.get(detail_url(company, job.slug)).json()
    assert body["acceptingApplications"] is False


@pytest.mark.parametrize("state", ["draft", "archived"])
def test_unpublished_and_archived_jobs_do_not_exist_for_the_public(anon_api, company, state):
    job = live_job(company, state=state)
    assert_problem(anon_api.get(detail_url(company, job.slug)), 404, "NOT_FOUND")


def test_a_never_published_job_in_review_is_404(anon_api, company):
    job = live_job(company, state="in_review", published_at=None)
    assert_problem(anon_api.get(detail_url(company, job.slug)), 404, "NOT_FOUND")


def test_an_inactive_job_is_404_and_not_listed(anon_api, company):
    job = live_job(company)
    job.status = "inactive"
    job.save()
    assert titles(anon_api.get(list_url(company))) == []
    assert_problem(anon_api.get(detail_url(company, job.slug)), 404, "NOT_FOUND")


def test_unknown_slug_and_unknown_company_are_404(anon_api, company):
    assert_problem(anon_api.get(detail_url(company, "no-such-job")), 404, "NOT_FOUND")
    assert_problem(anon_api.get("/api/v1/public/companies/nobody/jobs"), 404, "NOT_FOUND")
    assert_problem(anon_api.get("/api/v1/public/companies/nobody"), 404, "NOT_FOUND")


def test_another_companys_job_under_this_companys_path_is_404(anon_api, company, other_company):
    theirs = live_job(other_company, slug="their-job", title="Their job")
    assert_problem(anon_api.get(detail_url(company, theirs.slug)), 404, "NOT_FOUND")
    assert anon_api.get(detail_url(other_company, theirs.slug)).status_code == 200
    live_job(company, slug="our-job", title="Our job")
    assert titles(anon_api.get(list_url(company))) == ["Our job"]
    assert titles(anon_api.get(list_url(other_company))) == ["Their job"]


def test_an_inactive_company_is_404(anon_api, company):
    live_job(company)
    company.status = "inactive"
    company.save()
    assert_problem(anon_api.get(list_url(company)), 404, "NOT_FOUND")


# --- filters, search, paging -----------------------------------------------------------------------


@pytest.fixture
def catalogue(company):
    audit = DepartmentFactory(company=company, name="Audit", code="AUD")
    tax = DepartmentFactory(company=company, name="Tax", code="TAX")
    kanpur = LocationFactory(company=company, name="Kanpur")
    delhi = LocationFactory(company=company, name="Delhi")
    full = EmploymentTypeFactory(company=company, name="Full-time")
    intern = EmploymentTypeFactory(company=company, name="Internship")
    now = timezone.now()
    jobs = {
        "a": live_job(company, title="Audit Associate", slug="a", requisition__department=audit,
                      employment_type=full, locations=[kanpur], published_at=now,
                      description="Statutory audit work."),
        "b": live_job(company, title="Tax Manager", slug="b", requisition__department=tax,
                      employment_type=full, locations=[delhi, kanpur],
                      published_at=now - dt.timedelta(days=1), description="Direct tax."),
        "c": live_job(company, title="Articled Trainee", slug="c", requisition__department=audit,
                      employment_type=intern, locations=[delhi],
                      published_at=now - dt.timedelta(days=2), description="Learn on the job."),
    }  # fmt: skip
    return SimpleNamespace(
        audit=audit, tax=tax, kanpur=kanpur, delhi=delhi, full=full, intern=intern, jobs=jobs
    )


from types import SimpleNamespace  # noqa: E402


def test_default_order_is_newest_first(anon_api, company, catalogue):
    assert titles(anon_api.get(list_url(company))) == [
        "Audit Associate", "Tax Manager", "Articled Trainee",
    ]  # fmt: skip


def test_filter_by_department(anon_api, company, catalogue):
    resp = anon_api.get(list_url(company, department=catalogue.audit.id))
    assert titles(resp) == ["Audit Associate", "Articled Trainee"]
    both = anon_api.get(list_url(company, department=f"{catalogue.audit.id},{catalogue.tax.id}"))
    assert len(titles(both)) == 3


def test_filter_by_location_does_not_duplicate_jobs(anon_api, company, catalogue):
    resp = anon_api.get(list_url(company, location=catalogue.kanpur.id))
    assert titles(resp) == ["Audit Associate", "Tax Manager"]
    both = anon_api.get(list_url(company, location=f"{catalogue.kanpur.id},{catalogue.delhi.id}"))
    assert titles(both) == ["Audit Associate", "Tax Manager", "Articled Trainee"]
    assert both.json()["count"] == 3


def test_filter_by_employment_type(anon_api, company, catalogue):
    resp = anon_api.get(list_url(company, employmentType=catalogue.intern.id))
    assert titles(resp) == ["Articled Trainee"]


def test_filters_combine(anon_api, company, catalogue):
    resp = anon_api.get(
        list_url(company, department=catalogue.audit.id, location=catalogue.delhi.id)
    )
    assert titles(resp) == ["Articled Trainee"]


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("tax", ["Tax Manager"]),
        ("TRAINEE", ["Articled Trainee"]),
        ("statutory", ["Audit Associate"]),  # in the description
        ("delhi", ["Tax Manager", "Articled Trainee"]),  # a location name
        ("audit kanpur", ["Audit Associate"]),  # every word must match
        ("zzz", []),
    ],
)
def test_search(anon_api, company, catalogue, search, expected):
    assert titles(anon_api.get(list_url(company, search=search))) == expected


def test_search_treats_wildcards_as_text(anon_api, company, catalogue):
    assert titles(anon_api.get(list_url(company, search="%25"))) == []
    assert titles(anon_api.get(list_url(company, search="a'%3B--"))) == []


@pytest.mark.parametrize("param", ["department", "location", "employmentType"])
def test_a_bad_filter_value_is_a_400(anon_api, company, param):
    resp = anon_api.get(list_url(company, **{param: "not-an-id"}))
    assert resp.status_code == 400 and resp.json()["code"] == "VALIDATION_ERROR"


def test_facets_offer_only_values_in_use(anon_api, company, catalogue):
    LocationFactory(company=company, name="Unused place")
    facets = anon_api.get(list_url(company)).json()["facets"]
    assert [x["name"] for x in facets["departments"]] == ["Audit", "Tax"]
    assert [x["name"] for x in facets["locations"]] == ["Delhi", "Kanpur"]
    assert [x["name"] for x in facets["employmentTypes"]] == ["Full-time", "Internship"]
    assert set(facets["departments"][0]) == {"id", "name"}


def test_facets_ignore_the_current_filters_and_hidden_jobs(anon_api, company, catalogue):
    live_job(
        company,
        slug="hidden",
        visibility="link_only",
        locations=[LocationFactory(company=company, name="Secret city")],
    )
    facets = anon_api.get(list_url(company, department=catalogue.tax.id)).json()["facets"]
    assert len(facets["departments"]) == 2
    assert "Secret city" not in [x["name"] for x in facets["locations"]]


def test_paging_walks_every_job_once(anon_api, company):
    now = timezone.now()
    for index in range(30):
        live_job(company, title=f"Job {index:02d}", slug=f"job-{index:02d}",
                 published_at=now - dt.timedelta(minutes=index))  # fmt: skip
    first = anon_api.get(list_url(company, pageSize=25)).json()
    assert len(first["results"]) == 25 and first["count"] == 30 and first["nextCursor"]
    second = anon_api.get(list_url(company, pageSize=25, cursor=first["nextCursor"])).json()
    assert len(second["results"]) == 5 and second["nextCursor"] is None
    seen = [r["id"] for r in first["results"] + second["results"]]
    assert len(set(seen)) == 30


def test_a_bad_page_size_or_cursor_is_a_400(anon_api, company):
    assert anon_api.get(list_url(company, pageSize=7)).status_code == 400
    assert anon_api.get(list_url(company, cursor="garbage")).status_code == 400


def test_branding_values_are_checked_before_they_are_served(anon_api, company):
    company.brand_tokens = {
        "primary": "#112233", "accent": "red; background:url(x)",
        "headingFont": "Cormorant Garamond", "bodyFont": "x" * 80, "secretKey": "nope",
    }  # fmt: skip
    company.save()
    branding = anon_api.get(f"/api/v1/public/companies/{company.slug}").json()["branding"]
    assert branding["primary"] == "#112233" and branding["headingFont"] == "Cormorant Garamond"
    assert branding["accent"] is None and branding["bodyFont"] is None
    assert "secretKey" not in json.dumps(branding)
    assert branding["logoUrl"] is None


# --- CORS: per company allow-list ------------------------------------------------------------------


def test_an_allowed_origin_gets_cors_headers_and_no_credentials(anon_api, company, catalogue):
    resp = anon_api.get(list_url(company), HTTP_ORIGIN=ALLOWED)
    assert resp.status_code == 200
    assert resp["Access-Control-Allow-Origin"] == ALLOWED
    assert "Access-Control-Allow-Credentials" not in resp
    assert "origin" in resp["Vary"].lower()


def test_an_origin_the_company_has_not_allowed_is_refused_and_gets_no_header(
    anon_api, company, other_company, catalogue
):
    for origin in (
        "https://evil.example",
        "http://vdtc.co.in",
        "null",
        "https://vdtc.co.in.evil.example",
    ):
        resp = anon_api.get(list_url(company), HTTP_ORIGIN=origin)
        assert resp.status_code == 403 and resp.json()["code"] == "ORIGIN_NOT_ALLOWED", origin
        assert "Access-Control-Allow-Origin" not in resp, origin
        assert "formSchema" not in resp.content.decode()


def test_another_companys_origin_cannot_read_this_companys_jobs(
    anon_api, company, other_company, catalogue
):
    live_job(other_company, title="Vite job", slug="vite-job")
    refused = anon_api.get(list_url(company), HTTP_ORIGIN=OTHER_COMPANY_ORIGIN)
    assert_problem(refused, 403, "ORIGIN_NOT_ALLOWED")
    assert "Audit Associate" not in refused.content.decode()
    # ... while it reads its own
    own = anon_api.get(list_url(other_company), HTTP_ORIGIN=OTHER_COMPANY_ORIGIN)
    assert own.status_code == 200 and own["Access-Control-Allow-Origin"] == OTHER_COMPANY_ORIGIN
    # and the first company's origin is refused on the second company's jobs
    assert_problem(
        anon_api.get(list_url(other_company), HTTP_ORIGIN=ALLOWED), 403, "ORIGIN_NOT_ALLOWED"
    )
    # the same holds for the detail and the company endpoints
    assert_problem(
        anon_api.get(detail_url(company, "a"), HTTP_ORIGIN=OTHER_COMPANY_ORIGIN),
        403,
        "ORIGIN_NOT_ALLOWED",
    )
    assert_problem(
        anon_api.get(f"/api/v1/public/companies/{company.slug}", HTTP_ORIGIN=OTHER_COMPANY_ORIGIN),
        403,
        "ORIGIN_NOT_ALLOWED",
    )


def test_requests_without_an_origin_are_not_browsers_crossing_sites(anon_api, company, catalogue):
    resp = anon_api.get(list_url(company))
    assert resp.status_code == 200 and "Access-Control-Allow-Origin" not in resp


def test_the_apps_own_origin_is_always_allowed(anon_api, company, catalogue, settings):
    resp = anon_api.get(list_url(company), HTTP_ORIGIN=settings.PUBLIC_URL)
    assert resp.status_code == 200 and resp["Access-Control-Allow-Origin"] == settings.PUBLIC_URL


def test_editing_the_allow_list_takes_effect(anon_api, company, catalogue):
    new_origin = "https://careers.new-site.example"
    assert anon_api.get(list_url(company), HTTP_ORIGIN=new_origin).status_code == 403
    company.allowed_origins = [*company.allowed_origins, new_origin + "/"]
    company.save()
    clear_public_origins_cache()
    resp = anon_api.get(list_url(company), HTTP_ORIGIN=new_origin)
    assert resp.status_code == 200 and resp["Access-Control-Allow-Origin"] == new_origin
    company.allowed_origins = [o for o in company.allowed_origins if o != new_origin]
    company.save()
    clear_public_origins_cache()
    assert anon_api.get(list_url(company), HTTP_ORIGIN=new_origin).status_code == 403


def test_preflight_is_answered_for_allowed_origins_only(anon_api, company):
    allowed = anon_api.options(
        list_url(company),
        HTTP_ORIGIN=ALLOWED,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )
    assert allowed["Access-Control-Allow-Origin"] == ALLOWED
    assert "Access-Control-Allow-Credentials" not in allowed
    refused = anon_api.options(
        list_url(company),
        HTTP_ORIGIN="https://evil.example",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )
    assert "Access-Control-Allow-Origin" not in refused


@override_settings(BROWSER_ORIGIN_GUARD=True)
def test_public_writes_are_accepted_only_from_the_apps_own_origin(anon_api, company, settings):
    job = live_job(company)
    body = send_body(job)
    from_company_site = anon_api.post(SEND_URL, body, format="json", HTTP_ORIGIN=ALLOWED)
    assert_problem(from_company_site, 403, "ORIGIN_NOT_ALLOWED")
    from_app = anon_api.post(SEND_URL, body, format="json", HTTP_ORIGIN=settings.PUBLIC_URL)
    assert from_app.status_code == 200


def test_the_public_listing_is_rate_limited_per_ip(anon_api, company):
    url = f"/api/v1/public/companies/{company.slug}"
    # fixed one-minute windows: keep every call inside one window (a past moment)
    with time_machine.travel(dt.datetime(2026, 12, 1, 10, 0, 5, tzinfo=dt.UTC), tick=False):
        for _ in range(120):
            assert anon_api.get(url, REMOTE_ADDR="10.9.9.9").status_code == 200
        over = anon_api.get(url, REMOTE_ADDR="10.9.9.9")
        assert_problem(over, 429, "RATE_LIMITED")
        assert anon_api.get(url, REMOTE_ADDR="10.9.9.8").status_code == 200
