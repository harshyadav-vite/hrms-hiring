"""Rehire flow over HTTP (U58, v1.6 items 5a, 5b): rehire requisition -> approved -> job created ->
rehire defaults applied (own stage template, link only, short form, no test set) -> a candidate
applies through the short form."""

from __future__ import annotations

import pytest

from apps.applications.models import Application
from apps.assessments.models import Assessment
from apps.forms.models import Form, FormTemplate
from apps.jobs.models import JobPost
from apps.stages.factories import StageTemplateFactory
from tests.integration.v16.helpers import (
    answers,
    approve_requisition,
    assign_offer_template,
    base,
    check_offer_template,
    create_job,
    form_token_aged,
    ok,
    patch_job,
    publish_form,
    publish_ready_job,
    raise_rehire,
    rehire_defaults_url,
    requisition_body,
    set_checklist,
    set_panel,
    set_test_set,
    sign_in_candidate,
    submit,
    submit_requisition,
    upload_offer_template,
    upload_resume,
)
from tests.integration.w2.helpers import FUTURE

pytestmark = pytest.mark.django_db


def _set_defaults(api, hr, company, stage, visibility="link_only"):
    return ok(
        api(hr).put(
            rehire_defaults_url(company),
            {"stageTemplateId": str(stage.pk), "formTemplateId": None, "visibility": visibility},
            format="json",
        )
    )


def test_rehire_requisition_creates_a_job_with_defaults_and_short_form(
    company, department, hr_admin, hiring_manager, recruiter, panel_users, api, anon_api, sent_code
):
    stage = StageTemplateFactory(company=company, name="Rehire flow")
    _set_defaults(api, hr_admin, company, stage)
    # the short form: the company's "Rehire - short form" application template becomes the default
    std = api(hr_admin).post(f"{rehire_defaults_url(company)}/standard-form", {}, format="json")
    assert std.status_code in (200, 201), std.content
    assert FormTemplate.objects.filter(company=company, name="Rehire - short form").count() == 1

    req = raise_rehire(api, hiring_manager, company, department)
    ok(submit_requisition(api, hiring_manager, company, req))
    ok(approve_requisition(api, hr_admin, company, req))

    job_id = str(ok(create_job(api, recruiter, company, req), 201)["id"])
    job = JobPost.objects.get(pk=job_id)
    assert job.visibility == "link_only"
    assert job.stage_template_id == stage.pk
    assert not Assessment.objects.filter(job_post=job).exists(), "a rehire job gets no test set"
    draft = Form.objects.get(job_post=job).draft_schema
    question_ids = {q["id"] for sec in draft["sections"] for q in sec["items"]}
    assert "qformerempid" in question_ids, "the short form is the draft of the job's form"

    ok(
        patch_job(
            api,
            recruiter,
            company,
            job_id,
            {"description": "Return to the audit team.", "closingDate": FUTURE},
        )
    )
    ok(set_panel(api, recruiter, company, job_id, panel_users))
    # Publishing needs a test set with max marks (MAX_MARKS_MISSING). QUESTION-U58-01: the rehire
    # default adds none, so the hiring manager adds one by hand before review.
    ok(set_test_set(api, hiring_manager, company, job_id))
    ok(set_checklist(api, hiring_manager, company, job_id))
    template_id = str(ok(upload_offer_template(api, hr_admin, company), 201)["id"])
    ok(check_offer_template(api, hr_admin, company, template_id))
    ok(assign_offer_template(api, hiring_manager, company, job_id, template_id))
    ok(publish_form(api, recruiter, company, job_id), 201)
    published = publish_ready_job(
        api, company=company, hr=hr_admin, recruiter=recruiter, job_id=job_id
    )
    assert published["state"] == "published", published

    # link only: off the careers list, but the job's own link works
    listed = ok(anon_api.get(f"/api/v1/public/companies/{company.slug}/jobs"))
    rows = listed["results"] if isinstance(listed, dict) else listed
    assert job_id not in [row["id"] for row in rows], "a link-only job is not listed"
    assert (
        ok(
            anon_api.get(
                f"/api/v1/public/companies/{company.slug}/jobs/{JobPost.objects.get(pk=job_id).slug}"
            )
        )["id"]
        == job_id
    )

    # a candidate applies through the short form
    job.refresh_from_db()
    sign_in_candidate(anon_api, job, sent_code)
    up = ok(upload_resume(anon_api, job), 201)
    token = form_token_aged(anon_api, job)
    body = ok(
        submit(
            anon_api,
            job,
            token,
            answers(up["uploadId"], qformerempid="E0042"),
        ),
        201,
    )
    app = Application.objects.get(job_post=job)
    assert app.stage == "applied"
    assert body["number"] == app.number


def test_a_normal_requisition_job_is_not_touched_by_rehire_defaults(
    company, department, hr_admin, hiring_manager, recruiter, api
):
    stage = StageTemplateFactory(company=company, name="Rehire flow")
    _set_defaults(api, hr_admin, company, stage)
    resp = api(hiring_manager).post(
        f"{base(company)}/requisitions", requisition_body(department), format="json"
    )
    req = str(ok(resp, 201)["id"])
    ok(submit_requisition(api, hiring_manager, company, req))
    ok(approve_requisition(api, hr_admin, company, req))
    job = JobPost.objects.get(pk=ok(create_job(api, recruiter, company, req), 201)["id"])
    assert job.visibility == "public"
    assert job.stage_template_id is None
    assert not Form.objects.filter(
        job_post=job, draft_schema__sections__items__id="qformerempid"
    ).exists()


def test_standard_short_form_twice_leaves_one_template_and_one_selection(company, hr_admin, api):
    first = api(hr_admin).post(f"{rehire_defaults_url(company)}/standard-form", {}, format="json")
    second = api(hr_admin).post(f"{rehire_defaults_url(company)}/standard-form", {}, format="json")
    assert first.status_code in (200, 201) and second.status_code in (200, 201)
    assert FormTemplate.objects.filter(company=company, name="Rehire - short form").count() == 1
    assert ok(api(hr_admin).get(rehire_defaults_url(company)))["formTemplate"] is not None


def test_rehire_needs_former_employee_details(company, department, hiring_manager, api):
    body = requisition_body(department, reason="rehire", justification="Returning")
    resp = api(hiring_manager).post(f"{base(company)}/requisitions", body, format="json")
    assert resp.status_code == 400


@pytest.mark.xfail(
    strict=True,
    reason="BUG-U58-02: a rehire job with no test set cannot publish (MAX_MARKS_MISSING); "
    "the rehire rule says no test set, so publish readiness must not demand one",
)
def test_a_rehire_job_without_a_test_set_is_ready_and_publishes(
    company, department, hiring_manager, hr_admin, recruiter, panel_users, api
):
    stage = StageTemplateFactory(company=company, name="Rehire flow")
    _set_defaults(api, hr_admin, company, stage)
    req = raise_rehire(api, hiring_manager, company, department)
    ok(submit_requisition(api, hiring_manager, company, req))
    ok(approve_requisition(api, hr_admin, company, req))
    job_id = str(ok(create_job(api, recruiter, company, req), 201)["id"])
    ok(
        patch_job(
            api, recruiter, company, job_id, {"description": "Return.", "closingDate": FUTURE}
        )
    )
    ok(set_panel(api, recruiter, company, job_id, panel_users))
    ok(set_checklist(api, hiring_manager, company, job_id))
    template_id = str(ok(upload_offer_template(api, hr_admin, company), 201)["id"])
    ok(check_offer_template(api, hr_admin, company, template_id))
    ok(assign_offer_template(api, hiring_manager, company, job_id, template_id))
    ok(publish_form(api, recruiter, company, job_id), 201)
    # no set_test_set here: the rehire default adds none
    published = publish_ready_job(
        api, company=company, hr=hr_admin, recruiter=recruiter, job_id=job_id
    )
    assert published["state"] == "published"
