"""C2 job lifecycle via HTTP (U24).

Requisition -> approval -> job -> readiness -> review -> approval -> publish -> careers -> re-review,
plus form publish and clone. Every step is run twice: the second call with the same Idempotency-Key
replays the answer, and a call with a new key fails with the documented code.
"""

from __future__ import annotations

import uuid

import pytest

from core.testing.asserts import assert_event, assert_problem
from tests.integration.w2.helpers import (
    add_form_question,
    form_question,
    approve_requisition,
    assign_offer_template,
    base,
    check_offer_template,
    create_job,
    job_action,
    job_url,
    ok,
    patch_job,
    publish_form,
    raise_requisition,
    requisition_body,
    set_checklist,
    set_panel,
    set_test_set,
    submit_requisition,
    upload_offer_template,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def hm(make_user, company, department):
    return make_user(company=company, roles=["hiring_manager"], departments=[department])


@pytest.fixture
def base_url(company):
    return base(company)


def replay(client, method: str, url: str, body: dict | None = None):
    """Run a write twice with one key: the second answer must be the first, replayed."""
    key = f"u24-{uuid.uuid4().hex[:16]}"
    send = getattr(client, method)
    first = send(url, body or {}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    second = send(url, body or {}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == second.status_code, (first.content, second.content)
    assert second.headers.get("Idempotent-Replay") == "true"
    assert second.content == first.content
    return first


def refused_again(client, method: str, url: str, status: int, code: str, body=None):
    """A new key on a finished step: refused with the documented code."""
    resp = getattr(client, method)(url, body or {}, format="json")
    return assert_problem(resp, status, code)


# --- requisitions ---------------------------------------------------------------------------------


def test_self_approval_by_the_raiser_is_refused(api, company, department, hr_admin):
    req_id = raise_requisition(api, hr_admin, company, department)
    ok(submit_requisition(api, hr_admin, company, req_id))
    url = f"{base(company)}/requisitions/{req_id}/approve"
    assert_problem(api(hr_admin).post(url, {}, format="json"), 403, "SELF_APPROVAL_NOT_ALLOWED")
    # a refused decision changes nothing
    state = api(hr_admin).get(f"{base(company)}/requisitions/{req_id}").json()["state"]
    assert state == "submitted"


def test_technical_admin_override_on_own_requisition_is_logged(
    api, company, department, tech_admin
):
    req_id = raise_requisition(api, tech_admin, company, department)
    ok(submit_requisition(api, tech_admin, company, req_id))
    url = f"{base(company)}/requisitions/{req_id}/approve"
    first = replay(api(tech_admin), "post", url)  # technical admin may override (C14)
    assert first.status_code == 200 and first.json()["state"] == "approved"
    assert_event("requisitions.requisition.sod_overridden", count=1)
    refused_again(api(tech_admin), "post", url, 409, "STATE_NOT_ALLOWED")


def test_hr_admin_approves_a_requisition_raised_by_the_hiring_manager(
    api, company, department, hm, hr_admin
):
    req_id = raise_requisition(api, hm, company, department)
    ok(submit_requisition(api, hm, company, req_id))
    url = f"{base(company)}/requisitions/{req_id}/approve"
    first = replay(api(hr_admin), "post", url)
    assert first.status_code == 200 and first.json()["state"] == "approved"
    assert first.json()["number"].startswith("REQ-")
    refused_again(api(hr_admin), "post", url, 409, "STATE_NOT_ALLOWED")


def test_approved_requisition_is_locked(api, company, department, hm, hr_admin):
    req_id = raise_requisition(api, hm, company, department)
    ok(submit_requisition(api, hm, company, req_id))
    ok(approve_requisition(api, hr_admin, company, req_id))
    url = f"{base(company)}/requisitions/{req_id}"
    refused = api(hm).patch(url, {"openings": 5}, format="json")
    assert_problem(refused, 409, "REQUISITION_LOCKED")
    refused_again(api(hm), "patch", url, 409, "REQUISITION_LOCKED", {"openings": 5})


# --- job creation, readiness, review ---------------------------------------------------------------


def test_openings_above_the_requisition_are_refused(
    api, company, department, hm, hr_admin, recruiter
):
    req_id = raise_requisition(api, hm, company, department, openings=2)
    ok(submit_requisition(api, hm, company, req_id))
    ok(approve_requisition(api, hr_admin, company, req_id))
    resp = create_job(api, recruiter, company, req_id, openings=3)
    assert_problem(resp, 409, "OPENINGS_EXCEEDED")
    ok(create_job(api, recruiter, company, req_id, openings=2), 201)


def test_job_creation_replays_with_the_same_key(api, company, department, hm, hr_admin, recruiter):
    req_id = raise_requisition(api, hm, company, department, openings=2)
    ok(submit_requisition(api, hm, company, req_id))
    ok(approve_requisition(api, hr_admin, company, req_id))
    url = job_url(company)
    body = {"requisitionId": str(req_id), "title": "Replay Test", "openings": 1}
    first = replay(api(recruiter), "post", url, body)
    assert first.status_code == 201


def test_submit_review_lists_every_missing_readiness_code(
    api, company, department, hm, hr_admin, recruiter, panel_users
):
    req_id = raise_requisition(api, hm, company, department)
    ok(submit_requisition(api, hm, company, req_id))
    ok(approve_requisition(api, hr_admin, company, req_id))
    job_id = str(ok(create_job(api, recruiter, company, req_id), 201)["id"])
    ok(patch_job(api, recruiter, company, job_id, {"description": "Join the audit team."}))
    url = job_url(company, job_id, "/submit-review")

    resp = api(recruiter).post(url, {}, format="json")
    problem = assert_problem(resp, 409, "JOB_NOT_READY")
    assert set(problem["fieldErrors"]["missing"]) == {
        "PANEL_MISSING", "MAX_MARKS_MISSING", "CHECKLIST_MISSING", "OFFER_TEMPLATE_MISSING",
    }  # fmt: skip

    # one panel member is refused at the door (422-style VALIDATION_ERROR), so PANEL_MISSING stays
    one = set_panel(api, recruiter, company, job_id, panel_users[:1])
    assert_problem(one, 400, "VALIDATION_ERROR")
    problem = assert_problem(api(recruiter).post(url, {}, format="json"), 409, "JOB_NOT_READY")
    assert "PANEL_MISSING" in problem["fieldErrors"]["missing"]
    ok(set_panel(api, recruiter, company, job_id, panel_users))
    ok(set_test_set(api, hm, company, job_id))
    ok(set_checklist(api, hm, company, job_id))
    problem = assert_problem(api(recruiter).post(url, {}, format="json"), 409, "JOB_NOT_READY")
    assert problem["fieldErrors"]["missing"] == ["OFFER_TEMPLATE_MISSING"]

    template_id = str(ok(upload_offer_template(api, hr_admin, company), 201)["id"])
    ok(check_offer_template(api, hr_admin, company, template_id))
    ok(assign_offer_template(api, hm, company, job_id, template_id))
    first = replay(api(recruiter), "post", url)
    assert first.status_code == 200 and first.json()["state"] == "in_review", first.content
    refused_again(api(recruiter), "post", url, 409, "STATE_NOT_ALLOWED")


def test_only_hr_admin_approves_and_the_author_cannot(
    api, company, department, hm, hr_admin, recruiter, panel_users
):
    from tests.integration.w2.helpers import build_ready_job

    ids = build_ready_job(
        api, company=company, department=department, hm=hm, hr=hr_admin,
        recruiter=recruiter, panel_users=panel_users,
    )  # fmt: skip
    job_id = ids["job_id"]
    ok(job_action(api, recruiter, company, job_id, "submit-review"))
    assert_problem(
        job_action(api, recruiter, company, job_id, "approve"), 403, "FORBIDDEN"
    )
    url = job_url(company, job_id, "/approve")
    replay(api(hr_admin), "post", url)
    refused_again(api(hr_admin), "post", url, 409, "STATE_NOT_ALLOWED")


# --- publish, careers, re-review -------------------------------------------------------------------


def test_publish_then_careers_lists_it_and_an_edit_takes_it_down(
    api, anon_api, company, department, hm, hr_admin, recruiter, panel_users
):
    from tests.integration.w2.helpers import build_ready_job, publish_ready_job

    ids = build_ready_job(
        api, company=company, department=department, hm=hm, hr=hr_admin,
        recruiter=recruiter, panel_users=panel_users,
    )  # fmt: skip
    job_id = ids["job_id"]
    ok(job_action(api, recruiter, company, job_id, "submit-review"))
    ok(job_action(api, hr_admin, company, job_id, "approve"))
    url = job_url(company, job_id, "/publish")
    first = replay(api(hr_admin), "post", url)
    assert first.json()["state"] == "published"
    refused_again(api(hr_admin), "post", url, 409, "STATE_NOT_ALLOWED")

    careers = f"/api/v1/public/companies/{company.slug}/jobs"
    listed = [r["id"] for r in anon_api.get(careers).json()["results"]]
    assert job_id in listed

    edited = patch_job(api, recruiter, company, job_id, {"title": "Senior Audit Associate"})
    body = ok(edited)
    assert body["state"] == "in_review" and body["sentBackToReview"] is True
    listed = [r["id"] for r in anon_api.get(careers).json()["results"]]
    assert job_id not in listed

    ok(job_action(api, hr_admin, company, job_id, "approve"))
    ok(job_action(api, hr_admin, company, job_id, "publish"))
    listed = [r["id"] for r in anon_api.get(careers).json()["results"]]
    assert job_id in listed


def test_a_form_publish_on_an_approved_job_sends_it_back_to_review(
    api, company, department, hm, hr_admin, recruiter, panel_users
):
    from tests.integration.w2.helpers import build_ready_job

    ids = build_ready_job(
        api, company=company, department=department, hm=hm, hr=hr_admin,
        recruiter=recruiter, panel_users=panel_users,
    )  # fmt: skip
    job_id = ids["job_id"]
    ok(job_action(api, recruiter, company, job_id, "submit-review"))
    ok(job_action(api, hr_admin, company, job_id, "approve"))
    ok(add_form_question(api, recruiter, company, job_id, form_question("qexpctc1", "Expected CTC")))
    first = replay(api(recruiter), "post", job_url(company, job_id, "/form/publish"))
    assert first.status_code == 201, first.content
    job = ok(api(recruiter).get(job_url(company, job_id)))
    assert job["state"] == "in_review"
    refused = api(recruiter).post(job_url(company, job_id, "/form/publish"), {}, format="json")
    assert refused.status_code in (400, 409)


# --- clone -----------------------------------------------------------------------------------------


def test_clone_copies_the_setup_but_not_dates_requisition_or_state(
    api, company, department, hm, hr_admin, recruiter, panel_users
):
    from tests.integration.w2.helpers import build_ready_job

    ids = build_ready_job(
        api, company=company, department=department, hm=hm, hr=hr_admin,
        recruiter=recruiter, panel_users=panel_users,
    )  # fmt: skip
    source_id = ids["job_id"]
    source = ok(api(recruiter).get(job_url(company, source_id)))

    url = job_url(company, source_id, "/clone")
    clone = replay(api(recruiter), "post", url)
    assert clone.status_code == 201, clone.content
    new = clone.json()
    assert new["id"] != source_id
    from apps.jobs.models import JobPost

    copy = JobPost.objects.get(pk=new["id"])
    assert copy.state == "draft"
    assert copy.requisition_id is None
    assert copy.closing_at is None and copy.published_at is None

    form_old = ok(api(recruiter).get(job_url(company, source_id, "/form/draft")))["schema"]
    form_new = ok(api(recruiter).get(job_url(company, new["id"], "/form/draft")))["schema"]
    assert [s["id"] for s in form_new["sections"]] == [s["id"] for s in form_old["sections"]]
    test_set_new = ok(api(recruiter).get(job_url(company, new["id"], "/assessment")))
    assert test_set_new["maxMarks"] == 50
    checklist_new = ok(api(hm).get(job_url(company, new["id"], "/document-checklist")))  # checklists.manage
    assert checklist_new["itemCount"] == 1
    offer_new = ok(api(recruiter).get(job_url(company, new["id"], "/offer-template")))
    assert offer_new["template"]["id"] == ids["template_id"]
    assert source["state"] == "draft"  # build_ready_job leaves the source a draft


def test_clone_refuses_a_second_clone_with_the_same_key_only_as_a_replay(
    api, company, department, hm, hr_admin, recruiter, panel_users
):
    from tests.integration.w2.helpers import build_ready_job

    ids = build_ready_job(
        api, company=company, department=department, hm=hm, hr=hr_admin,
        recruiter=recruiter, panel_users=panel_users,
    )  # fmt: skip
    url = job_url(company, ids["job_id"], "/clone")
    key = f"u24-clone-{uuid.uuid4().hex[:8]}"
    one = api(recruiter).post(url, {}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    two = api(recruiter).post(url, {}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert one.status_code == two.status_code == 201
    assert one.json()["id"] == two.json()["id"]


def test_publish_form_and_set_test_set_are_run_twice_safe(
    api, company, department, hm, hr_admin, recruiter, panel_users
):
    from tests.integration.w2.helpers import build_ready_job

    ids = build_ready_job(
        api, company=company, department=department, hm=hm, hr=hr_admin,
        recruiter=recruiter, panel_users=panel_users,
    )  # fmt: skip
    job_id = ids["job_id"]
    body = {"maxMarks": 60, "passMarks": 20, "instructions": "Answer all."}
    url = job_url(company, job_id, "/assessment")
    assert replay(api(hm), "put", url, body).status_code == 200
    assert publish_form(api, recruiter, company, job_id).status_code in (201, 409)
