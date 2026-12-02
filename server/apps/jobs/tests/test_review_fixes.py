"""Review fixes (C7): SoD on re-review, panel-only masking, named manager, readiness at publish."""

import pytest

from apps.jobs.factories import JobPostFactory
from apps.jobs.models import JobPost
from apps.masters.models import Department
from apps.requisitions.factories import RequisitionFactory, member
from core.models import Event
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc/jobs"


def test_the_editor_who_sent_a_post_back_cannot_approve_it(company, api, tech_admin):
    author = member(company, ["recruiter"])
    job = JobPostFactory(company=company, created_by=author, state="published", description="Text")
    editor, other = member(company, ["hr_admin"]), member(company, ["hr_admin"])
    edit = api(editor).patch(f"{BASE}/{job.pk}", {"title": "Renamed"}, format="json")
    assert edit.json()["state"] == "in_review"
    body = api(editor).get(f"{BASE}/{job.pk}").json()
    assert (
        "approve" not in body["actions"]
        and "edit sent this post back" in body["actionNotes"]["approve"]
    )
    assert_problem(
        api(editor).post(f"{BASE}/{job.pk}/approve", {}, format="json"),
        403,
        "SELF_APPROVAL_NOT_ALLOWED",
    )
    assert api(other).post(f"{BASE}/{job.pk}/approve", {}, format="json").status_code == 200


def test_the_technical_admin_may_approve_their_own_re_review_edit_and_it_is_logged(
    company, api, tech_admin
):
    job = JobPostFactory(
        company=company, created_by=member(company, ["recruiter"]), state="published"
    )
    assert (
        api(tech_admin).patch(f"{BASE}/{job.pk}", {"title": "Renamed"}, format="json").status_code
        == 200
    )
    resp = api(tech_admin).post(f"{BASE}/{job.pk}/approve", {}, format="json")
    assert resp.status_code == 200
    event = Event.objects.get(event_type="jobs.job.approved", subject_id=job.pk)
    assert event.payload["override"] == "approvals.override_sod"


@pytest.fixture
def panel_hm(company):
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    return member(company, ["hiring_manager"], departments=[other])


def test_a_panel_only_viewer_sees_no_requisition_and_only_public_salary(
    company, department, panel_hm, hr_admin, api
):
    job = JobPostFactory(
        company=company, requisition__department=department, salary_min=500000, salary_max=900000,
        show_salary=False, panel=[panel_hm, member(company, ["panel_member"])],
    )  # fmt: skip
    seen = api(panel_hm).get(f"{BASE}/{job.pk}").json()
    assert seen["panelOnly"] is True
    assert seen["requisition"] is None and seen["salaryMin"] is None and seen["salaryMax"] is None
    JobPost.objects.filter(pk=job.pk).update(show_salary=True)
    shown = api(panel_hm).get(f"{BASE}/{job.pk}").json()
    assert (shown["salaryMin"], shown["salaryMax"]) == (500000, 900000) and shown[
        "requisition"
    ] is None
    staff = api(hr_admin).get(f"{BASE}/{job.pk}").json()
    assert staff["requisition"]["id"] == str(job.requisition_id) and staff["salaryMin"] == 500000


def test_a_hiring_manager_keeps_sight_of_a_post_in_a_department_outside_their_own(
    company, department, hiring_manager, api
):
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    req = RequisitionFactory(
        company=company, department=other, openings=2, raised_by=hiring_manager
    )
    resp = api(hiring_manager).post(BASE, {"requisitionId": str(req.pk)}, format="json")
    assert resp.status_code == 201
    job = JobPost.objects.get(pk=resp.json()["id"])
    assert job.hiring_manager == hiring_manager
    assert api(hiring_manager).get(f"{BASE}/{job.pk}").status_code == 200
    assert str(job.pk) in {r["id"] for r in api(hiring_manager).get(BASE).json()["results"]}
    # moving a draft to such a requisition does the same
    own = JobPostFactory(
        company=company, requisition__department=department, created_by=hiring_manager
    )
    req2 = RequisitionFactory(
        company=company, department=other, openings=1, raised_by=hiring_manager
    )
    moved = api(hiring_manager).patch(
        f"{BASE}/{own.pk}", {"requisitionId": str(req2.pk), "openings": 1}, format="json"
    )
    assert moved.status_code == 200 and moved.json()["hiringManager"]["id"] == str(
        hiring_manager.pk
    )


def test_publish_and_reopen_re_run_readiness(company, hr_admin, api, readiness):
    approved = JobPostFactory(company=company, state="approved", description="Text")
    closed = JobPostFactory(company=company, state="closed", description="Text")
    readiness.register("documents", lambda j: ["CHECKLIST_MISSING"])
    resp = api(hr_admin).post(f"{BASE}/{approved.pk}/publish", {}, format="json")
    assert_problem(resp, 409, "JOB_NOT_READY")
    assert resp.json()["fieldErrors"]["missing"] == ["CHECKLIST_MISSING"]
    again = api(hr_admin).post(
        f"{BASE}/{closed.pk}/reopen", {"closingDate": "2099-12-31"}, format="json"
    )
    assert_problem(again, 409, "JOB_NOT_READY")
    approved.refresh_from_db(), closed.refresh_from_db()
    assert (approved.state, closed.state) == ("approved", "closed")
    readiness._items.pop("documents")
    assert api(hr_admin).post(f"{BASE}/{approved.pk}/publish", {}, format="json").status_code == 200
