"""Job create / details endpoints (C1): permission matrix, scoping, F03, slug, re-review, stale write."""

import datetime as dt
import threading

import pytest
from django.db import connection

from apps.jobs.factories import JobPostFactory
from apps.jobs.models import JobPost, JobReview
from apps.masters.models import Department
from apps.requisitions.factories import (
    EmploymentTypeFactory,
    LocationFactory,
    RequisitionFactory,
    member,
)
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/jobs"


@pytest.fixture
def req(company, department):
    return RequisitionFactory(company=company, department=department, openings=3)


def make_job(company, **kwargs):
    kwargs.setdefault("state", "draft")
    return JobPostFactory(company=company, **kwargs)


# --- permission matrix ---------------------------------------------------------------------


def test_permission_matrix(hr_admin, recruiter, hiring_manager, panel_user, outsider, req):
    assert_permission_matrix(
        BASE, "get", allowed=[hr_admin, recruiter, hiring_manager], denied=[panel_user, outsider]
    )
    assert_permission_matrix(
        f"{BASE}/eligible-requisitions",
        "get",
        allowed=[hr_admin, recruiter, hiring_manager],
        denied=[panel_user, outsider],
    )
    assert_permission_matrix(
        f"{BASE}/people",
        "get",
        allowed=[hr_admin, recruiter, hiring_manager],
        denied=[panel_user, outsider],
    )
    assert_permission_matrix(
        f"{BASE}/export",
        "get",
        allowed=[hr_admin, recruiter, hiring_manager],
        denied=[panel_user, outsider],
    )
    assert_permission_matrix(
        BASE,
        "post",
        allowed=[hr_admin, recruiter, hiring_manager],
        denied=[panel_user, outsider],
        data_factory=lambda u: {"requisitionId": str(req.pk), "openings": 1},
    )


def test_detail_and_patch_matrix(
    company, department, hr_admin, recruiter, hiring_manager, panel_user, outsider, api
):
    job = make_job(company, requisition__department=department)
    url = f"{BASE}/{job.pk}"
    # staff with jobs.view read; the panel-only user sees nothing of a job they are not on
    for user in (hr_admin, recruiter, hiring_manager):
        assert api(user).get(url).status_code == 200
    assert api(panel_user).get(url).status_code == 404  # not visible: not on its panel
    assert_other_company_denied(api(outsider), "get", url)
    assert_other_company_denied(api(outsider), "patch", url, {"title": "x"})
    # PATCH needs jobs.create
    assert api(recruiter).patch(url, {"title": "New title"}, format="json").status_code == 200
    assert api(panel_user).patch(url, {"title": "x"}, format="json").status_code == 403


def test_another_company_job_is_404_for_that_companys_admin(company, other_company, outsider, api):
    job = make_job(company)
    resp = api(outsider).get(f"/api/v1/c/vite/jobs/{job.pk}")
    assert_problem(resp, 404, "NOT_FOUND")


def test_panel_only_user_reads_but_never_edits_or_sees_role_keys(company, department, api):
    # a hiring manager of ANOTHER department who sits on this job's panel
    other_dept = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = member(company, ["hiring_manager"], departments=[other_dept])
    job = make_job(
        company, requisition__department=department, panel=[hm, member(company, ["panel_member"])]
    )
    client = api(hm)
    got = client.get(f"{BASE}/{job.pk}")
    assert got.status_code == 200
    body = got.json()
    assert body["panelOnly"] is True and body["editable"] is False and body["actions"] == []
    # role keys do not leak onto this job: no edit, no list entry
    assert_problem(
        client.patch(f"{BASE}/{job.pk}", {"title": "x"}, format="json"), 403, "FORBIDDEN"
    )
    assert client.get(BASE).json()["count"] == 0
    # a plain panel_member on the panel can read but has no jobs.* keys at all
    pm = member(company, ["panel_member"])
    job.panel.add(pm)
    assert api(pm).get(f"{BASE}/{job.pk}").status_code == 200
    assert api(pm).get(BASE).status_code == 403


def test_hiring_manager_sees_only_own_department_and_named_jobs(
    company, department, hiring_manager, api
):
    own = make_job(company, requisition__department=department)
    other_dept = Department.objects.create(company=company, name="Tax", code="TAX")
    foreign = make_job(company, requisition__department=other_dept)
    named = make_job(company, requisition__department=other_dept, hiring_manager=hiring_manager)
    ids = {r["id"] for r in api(hiring_manager).get(BASE).json()["results"]}
    assert ids == {str(own.pk), str(named.pk)}
    assert api(hiring_manager).get(f"{BASE}/{foreign.pk}").status_code == 404


def test_list_rows_carry_the_department_id_and_name(company, department, hiring_manager, api):
    own = make_job(company, requisition__department=department)
    other_dept = Department.objects.create(company=company, name="Tax", code="TAX")
    named = make_job(company, requisition__department=other_dept, hiring_manager=hiring_manager)
    rows = {r["id"]: r for r in api(hiring_manager).get(BASE).json()["results"]}
    assert rows[str(own.pk)]["departmentId"] == str(department.pk)
    assert rows[str(own.pk)]["departmentName"] == department.name
    assert rows[str(named.pk)]["departmentId"] == str(other_dept.pk)
    # own-department scoping is visible: a row outside the manager's department is one they manage
    assert {r["departmentId"] for r in rows.values() if r["id"] != str(named.pk)} == {
        str(department.pk)
    }


def test_list_rows_carry_the_same_public_link_as_the_job_detail(
    company, department, hiring_manager, api
):
    job = make_job(company, requisition__department=department)
    client = api(hiring_manager)
    row = next(r for r in client.get(BASE).json()["results"] if r["id"] == str(job.pk))
    detail = client.get(f"{BASE}/{job.pk}").json()
    assert row["publicUrl"] == detail["publicUrl"]
    assert row["publicUrl"].endswith(f"/careers/{company.slug}/jobs/{job.slug}")


# --- eligible requisitions and create ------------------------------------------------------


def test_eligible_requisitions_lists_free_openings_and_scopes_hiring_managers(
    company, department, hr_admin, hiring_manager, api
):
    mine = RequisitionFactory(company=company, department=department, openings=3, state="approved")
    other_dept = Department.objects.create(company=company, name="Tax", code="TAX")
    foreign = RequisitionFactory(company=company, department=other_dept, openings=2)
    RequisitionFactory(company=company, department=department, state="submitted")  # not approved
    full = RequisitionFactory(company=company, department=department, openings=1)
    make_job(company, requisition=full, openings=1)  # fully used
    make_job(company, requisition=mine, openings=2, state="archived")  # archived frees openings
    make_job(company, requisition=mine, openings=1)
    RequisitionFactory(openings=5)  # another company

    rows = {
        r["id"]: r for r in api(hr_admin).get(f"{BASE}/eligible-requisitions").json()["results"]
    }
    assert set(rows) == {str(mine.pk), str(foreign.pk)}
    assert rows[str(mine.pk)]["remaining"] == 2 and rows[str(mine.pk)]["openings"] == 3
    hm_rows = api(hiring_manager).get(f"{BASE}/eligible-requisitions").json()["results"]
    assert {r["id"] for r in hm_rows} == {str(mine.pk)}


def test_create_from_approved_requisition(company, hr_admin, req, api):
    resp = api(hr_admin).post(BASE, {"requisitionId": str(req.pk)}, format="json")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    job = JobPost.objects.get(pk=body["id"])
    assert body["state"] == "draft" and body["title"] == req.role_title
    assert body["slug"] == "audit-associate" and job.department == req.department
    assert body["openings"] == 3  # defaults to what is left
    assert body["requisition"]["id"] == str(req.pk)
    assert job.created_by == hr_admin and job.company == company
    assert body["publicUrl"].endswith("/careers/vdtc/jobs/audit-associate")
    assert body["editable"] is True and body["readiness"]["ready"] is False
    assert body["readiness"]["details"] == ["description"]  # description still empty
    assert_event("jobs.job.created", subject=job)
    assert Event.objects.get(event_type="jobs.job.created").payload["after"]["openings"] == 3


def test_create_repeat_with_same_key_replays_not_duplicates(hr_admin, req, api):
    client = api(hr_admin)
    client.auto_key = False
    first = client.post(
        BASE,
        {"requisitionId": str(req.pk), "openings": 1},
        format="json",
        HTTP_IDEMPOTENCY_KEY="key-12345678",
    )
    again = client.post(
        BASE,
        {"requisitionId": str(req.pk), "openings": 1},
        format="json",
        HTTP_IDEMPOTENCY_KEY="key-12345678",
    )
    assert first.status_code == again.status_code == 201
    assert again.headers.get("Idempotent-Replay") == "true"
    assert first.json()["id"] == again.json()["id"]
    assert JobPost.objects.count() == 1
    assert_problem(
        client.post(BASE, {"requisitionId": str(req.pk)}, format="json", HTTP_IDEMPOTENCY_KEY=""),
        400,
        "IDEMPOTENCY_KEY_REQUIRED",
    )


def test_create_refuses_bad_requisitions(
    company, department, hr_admin, hiring_manager, api, other_company
):
    draft = RequisitionFactory(company=company, department=department, state="submitted")
    resp = api(hr_admin).post(BASE, {"requisitionId": str(draft.pk)}, format="json")
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    foreign = RequisitionFactory(company=other_company)
    assert_problem(
        api(hr_admin).post(BASE, {"requisitionId": str(foreign.pk)}, format="json"),
        404,
        "NOT_FOUND",
    )
    # a hiring manager cannot open a job for another department's requisition
    other_dept = Department.objects.create(company=company, name="Tax", code="TAX")
    hidden = RequisitionFactory(company=company, department=other_dept)
    assert_problem(
        api(hiring_manager).post(BASE, {"requisitionId": str(hidden.pk)}, format="json"),
        404,
        "NOT_FOUND",
    )
    assert JobPost.objects.count() == 0


def test_openings_cannot_exceed_the_requisition(company, hr_admin, req, api):
    client = api(hr_admin)
    assert (
        client.post(BASE, {"requisitionId": str(req.pk), "openings": 2}, format="json").status_code
        == 201
    )
    resp = client.post(BASE, {"requisitionId": str(req.pk), "openings": 2}, format="json")
    assert_problem(resp, 409, "OPENINGS_EXCEEDED")
    assert "openings" in resp.json()["fieldErrors"]
    assert (
        client.post(BASE, {"requisitionId": str(req.pk), "openings": 1}, format="json").status_code
        == 201
    )
    # nothing is left, so even the default amount is refused
    assert_problem(
        client.post(BASE, {"requisitionId": str(req.pk)}, format="json"), 409, "OPENINGS_EXCEEDED"
    )
    assert JobPost.objects.filter(requisition=req).count() == 2


def test_editing_openings_is_checked_against_the_requisition(company, hr_admin, req, api):
    first = make_job(company, requisition=req, openings=2)
    make_job(company, requisition=req, openings=1)
    client = api(hr_admin)
    assert_problem(
        client.patch(f"{BASE}/{first.pk}", {"openings": 3}, format="json"), 409, "OPENINGS_EXCEEDED"
    )
    assert client.patch(f"{BASE}/{first.pk}", {"openings": 1}, format="json").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_two_concurrent_creates_cannot_exceed_the_openings(company, department, hr_admin, api):
    req = RequisitionFactory(company=company, department=department, openings=3)
    results: list[int] = []

    def go():
        try:
            resp = api(hr_admin).post(
                BASE, {"requisitionId": str(req.pk), "openings": 2}, format="json"
            )
            results.append(resp.status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [201, 409]
    assert sum(j.openings for j in JobPost.objects.filter(requisition=req)) == 2


def test_slugs_are_unique_per_company_and_editable_only_in_draft(
    company, other_company, hr_admin, req, api
):
    client = api(hr_admin)
    a = client.post(
        BASE,
        {"requisitionId": str(req.pk), "title": "Senior Auditor!", "openings": 1},
        format="json",
    ).json()
    b = client.post(
        BASE,
        {"requisitionId": str(req.pk), "title": "Senior Auditor!", "openings": 1},
        format="json",
    ).json()
    assert (a["slug"], b["slug"]) == ("senior-auditor", "senior-auditor-2")
    # the same slug in another company is fine
    JobPostFactory(company=other_company, slug="senior-auditor")
    # editing
    ok = client.patch(f"{BASE}/{b['id']}", {"slug": "auditor-two"}, format="json")
    assert ok.status_code == 200 and ok.json()["slug"] == "auditor-two"
    clash = client.patch(f"{BASE}/{b['id']}", {"slug": "senior-auditor"}, format="json")
    assert_problem(clash, 400, "SLUG_TAKEN")
    assert_problem(
        client.patch(f"{BASE}/{b['id']}", {"slug": "Bad Slug"}, format="json"),
        400,
        "VALIDATION_ERROR",
    )
    job = make_job(company, state="approved", requisition=req, openings=1)
    assert_problem(
        client.patch(f"{BASE}/{job.pk}", {"slug": "fixed-link"}, format="json"),
        409,
        "STATE_NOT_ALLOWED",
    )


# --- editing -------------------------------------------------------------------------------


def test_edit_tab_one_fields(company, department, hr_admin, hiring_manager, recruiter, api):
    job = make_job(company, requisition__department=department)
    loc = LocationFactory(company=company, name="Delhi")
    et = EmploymentTypeFactory(company=company, name="Full-time")
    resp = api(hr_admin).patch(
        f"{BASE}/{job.pk}",
        {
            "title": "  Audit Manager ",
            "locationIds": [str(loc.pk)],
            "employmentTypeId": str(et.pk),
            "expMin": {"years": 3, "months": 6},
            "expMax": {"years": 7, "months": 0},
            "openings": 1,
            "salaryMin": 600000,
            "salaryMax": 900000,
            "showSalary": True,
            "description": "Lead audits.",
            "responsibilities": "Plan.",
            "requirements": "CA.",
            "skills": ["Audit", "audit", " Tally "],
            "hiringManagerId": str(hiring_manager.pk),
            "recruiterIds": [str(recruiter.pk)],
            "closingDate": (dt.date.today() + dt.timedelta(days=30)).isoformat(),
        },
        format="json",
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["title"] == "Audit Manager" and body["skills"] == ["Audit", "Tally"]
    assert body["expMin"] == {"years": 3, "months": 6} and body["expMax"] == {
        "years": 7,
        "months": 0,
    }
    assert body["locations"] == [{"id": str(loc.pk), "name": "Delhi"}]
    assert body["salaryMin"] == 600000 and body["showSalary"] is True
    assert body["hiringManager"]["id"] == str(hiring_manager.pk)
    assert body["closingAt"].endswith("Z") and body["closingDate"]
    job.refresh_from_db()
    assert (
        job.closing_at.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%H:%M")
        == "23:59"
    )
    event = Event.objects.filter(event_type="jobs.job.updated", subject_id=job.pk).get()
    assert (
        "title" in event.payload["after"]
        and event.payload["before"]["title"] != event.payload["after"]["title"]
    )


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"title": "   "}, "title"),
        ({"expMin": {"years": 2, "months": 12}}, "expMin"),
        ({"expMin": {"years": 5, "months": 0}, "expMax": {"years": 4, "months": 11}}, "expMax"),
        ({"salaryMin": 900000, "salaryMax": 600000}, "salaryMax"),
        ({"openings": 0}, "openings"),
        ({"closingDate": "2020-01-01"}, "closingDate"),
        ({"description": "x" * 20_001}, "description"),
        ({"skills": ["y" * 61]}, "skills"),
    ],
)
def test_edit_validation(company, hr_admin, api, payload, field):
    job = make_job(company)
    resp = api(hr_admin).patch(f"{BASE}/{job.pk}", payload, format="json")
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert field in resp.json()["fieldErrors"]


def test_edit_refuses_foreign_masters_and_people(company, other_company, hr_admin, api):
    job = make_job(company)
    foreign_loc = LocationFactory(company=other_company)
    foreign_et = EmploymentTypeFactory(company=other_company)
    foreign_user = member(other_company, ["recruiter"])
    client = api(hr_admin)
    for payload, field in (
        ({"locationIds": [str(foreign_loc.pk)]}, "locationIds"),
        ({"employmentTypeId": str(foreign_et.pk)}, "employmentTypeId"),
        ({"hiringManagerId": str(foreign_user.pk)}, "hiringManagerId"),
        ({"recruiterIds": [str(foreign_user.pk)]}, "recruiterIds"),
    ):
        resp = client.patch(f"{BASE}/{job.pk}", payload, format="json")
        assert_problem(resp, 400, "VALIDATION_ERROR")
        assert field in resp.json()["fieldErrors"]


def test_requisition_can_be_swapped_only_in_draft_and_must_belong_to_company(
    company, department, hr_admin, req, other_company, api
):
    job = make_job(company, requisition=req, openings=1)
    other_req = RequisitionFactory(company=company, department=department, openings=1)
    client = api(hr_admin)
    ok = client.patch(f"{BASE}/{job.pk}", {"requisitionId": str(other_req.pk)}, format="json")
    assert ok.status_code == 200 and ok.json()["requisition"]["id"] == str(other_req.pk)
    foreign = RequisitionFactory(company=other_company)
    assert_problem(
        client.patch(f"{BASE}/{job.pk}", {"requisitionId": str(foreign.pk)}, format="json"),
        404,
        "NOT_FOUND",
    )
    full = RequisitionFactory(company=company, department=department, openings=1)
    make_job(company, requisition=full, openings=1)
    assert_problem(
        client.patch(f"{BASE}/{job.pk}", {"requisitionId": str(full.pk)}, format="json"),
        409,
        "OPENINGS_EXCEEDED",
    )


def test_stale_write_is_refused(company, hr_admin, api):
    job = make_job(company)
    client = api(hr_admin)
    seen = client.get(f"{BASE}/{job.pk}").json()["updatedAt"]
    assert (
        client.patch(
            f"{BASE}/{job.pk}", {"title": "First", "expectedUpdatedAt": seen}, format="json"
        ).status_code
        == 200
    )
    stale = client.patch(
        f"{BASE}/{job.pk}", {"title": "Second", "expectedUpdatedAt": seen}, format="json"
    )
    assert_problem(stale, 409, "STALE_WRITE")
    job.refresh_from_db()
    assert job.title == "First"


@pytest.mark.parametrize("state", ["in_review", "closed", "archived"])
def test_locked_states_refuse_edits(company, hr_admin, api, state):
    job = make_job(company, state=state)
    resp = api(hr_admin).patch(f"{BASE}/{job.pk}", {"title": "Changed"}, format="json")
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    body = api(hr_admin).get(f"{BASE}/{job.pk}").json()
    assert body["editable"] is False and body["readOnlyReason"]


# --- re-review (title, description, salary) ------------------------------------------------

RE_REVIEW = [
    {"title": "Renamed"},
    {"description": "Different text."},
    {"responsibilities": "Different duties."},
    {"requirements": "Different needs."},
    {"salaryMin": 100},
    {"salaryMax": 9_000_000},
    {"showSalary": True},
]
NO_RE_REVIEW = [
    {"openings": 1},
    {"skills": ["Excel"]},
    {"expMin": {"years": 1, "months": 0}},
    {"closingDate": (dt.date.today() + dt.timedelta(days=9)).isoformat()},
    {"employmentTypeId": "ET"},
    {"locationIds": ["LOC"]},
]


@pytest.mark.parametrize("state", ["approved", "published", "paused"])
@pytest.mark.parametrize("payload", RE_REVIEW, ids=lambda p: next(iter(p)))
def test_public_edits_of_live_posts_send_them_back_to_review(
    company, hr_admin, api, state, payload
):
    job = make_job(company, state=state, openings=1)
    resp = api(hr_admin).patch(f"{BASE}/{job.pk}", payload, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["state"] == "in_review" and resp.json()["sentBackToReview"] is True
    assert JobReview.objects.get(job_post=job).action == "auto_returned"
    assert_event("jobs.job.auto_returned", subject=job)


@pytest.mark.parametrize("state", ["approved", "published", "paused"])
@pytest.mark.parametrize("payload", NO_RE_REVIEW, ids=lambda p: next(iter(p)))
def test_other_edits_of_live_posts_only_log(company, hr_admin, api, state, payload):
    job = make_job(company, state=state, openings=2)
    et = EmploymentTypeFactory(company=company)
    loc = LocationFactory(company=company)
    payload = {
        k: (str(et.pk) if v == "ET" else [str(loc.pk)] if v == ["LOC"] else v)
        for k, v in payload.items()
    }
    resp = api(hr_admin).patch(f"{BASE}/{job.pk}", payload, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["state"] == state and resp.json()["sentBackToReview"] is False
    assert not JobReview.objects.filter(job_post=job).exists()
    assert_event("jobs.job.updated", subject=job)


def test_editing_a_draft_never_triggers_review_and_a_noop_logs_nothing(company, hr_admin, api):
    job = make_job(company, description="Same")
    client = api(hr_admin)
    assert (
        client.patch(f"{BASE}/{job.pk}", {"title": "A new title"}, format="json").json()["state"]
        == "draft"
    )
    before = Event.objects.filter(event_type="jobs.job.updated").count()
    client.patch(f"{BASE}/{job.pk}", {"description": "Same"}, format="json")
    assert Event.objects.filter(event_type="jobs.job.updated").count() == before


def test_list_filters_sort_and_columns(company, department, hr_admin, api):
    a = make_job(company, requisition__department=department, title="Alpha", state="published")
    b = make_job(company, requisition__department=department, title="Bravo", openings=5)
    client = api(hr_admin)
    body = client.get(BASE, {"sort": "title"}).json()
    assert [r["title"] for r in body["results"]] == ["Alpha", "Bravo"]
    row = body["results"][0]
    assert {
        "id",
        "state",
        "departmentId",
        "departmentName",
        "locations",
        "openings",
        "hiredCount",
        "hiringManagerName",
        "closingAt",
        "applicationsCount",
        "updatedAt",
    } <= set(row)
    assert [r["id"] for r in client.get(BASE, {"state": "published"}).json()["results"]] == [
        str(a.pk)
    ]
    assert [r["id"] for r in client.get(BASE, {"search": "brav"}).json()["results"]] == [str(b.pk)]
    assert client.get(BASE, {"state": "bogus"}).status_code == 400


def test_export_downloads_the_filtered_list(company, hr_admin, api):
    make_job(company, title="Alpha")
    resp = api(hr_admin).get(
        f"{BASE}/export", {"format": "csv", "columns": "title,state,department,closing,hiredCount"}
    )
    assert resp.status_code == 200 and b"Alpha" in resp.content
    assert api(hr_admin).get(f"{BASE}/export", {"format": "csv"}).status_code == 200  # all columns
    assert api(hr_admin).get(BASE, {"sort": "closing"}).status_code == 200
