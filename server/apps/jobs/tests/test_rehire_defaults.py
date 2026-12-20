"""Rehire job defaults (U57): settings API matrix, cross-company ids, create hooks, standard form."""

import pytest

from apps.assessments.models import Assessment
from apps.forms.factories import FormTemplateFactory
from apps.forms.models import Form, FormTemplate
from apps.jobs.models import JobPost, RehireDefaults
from apps.jobs.services.create_job import create_job
from apps.requisitions.factories import RequisitionFactory
from apps.requisitions.models import Requisition
from apps.stages.factories import StageTemplateFactory
from core import registries
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

URL = "/api/v1/c/vdtc/settings/rehire-defaults"
STD = f"{URL}/standard-form"
JOBS = "/api/v1/c/vdtc/jobs"


def put_body(stage=None, form=None, visibility="link_only"):
    return {
        "stageTemplateId": str(stage.pk) if stage else None,
        "formTemplateId": str(form.pk) if form else None,
        "visibility": visibility,
    }


def rehire_req(company, department, **kwargs):
    return RequisitionFactory(
        company=company,
        department=department,
        reason=Requisition.REASON_REHIRE,
        former_employee_name="Asha Rao",
        former_employee_id="E0042",
        **kwargs,
    )


# --- settings API ---------------------------------------------------------------------------


def test_permission_matrix(
    company, hr_admin, tech_admin, recruiter, hiring_manager, panel_user, outsider
):
    for method, url, data in [("get", URL, None), ("put", URL, put_body()), ("post", STD, {})]:
        assert_permission_matrix(
            url,
            method,
            allowed=[hr_admin, tech_admin],
            denied=[recruiter, hiring_manager, panel_user],
            data_factory=(lambda _u, d=data: d) if data is not None else None,
        )
    from core.testing.clients import client_for

    for method, url, data in [("get", URL, None), ("put", URL, put_body()), ("post", STD, {})]:
        assert_other_company_denied(client_for(outsider), method, url, data)


def test_key_is_held_by_hr_admin_only():
    from apps.jobs import permissions

    assert "jobs.defaults.manage" in permissions.ROLE_GRANTS["hr_admin"]
    assert "jobs.defaults.manage" not in permissions.ROLE_GRANTS["recruiter"]
    assert "jobs.defaults.manage" not in permissions.ROLE_GRANTS["hiring_manager"]


def test_signed_out_is_refused(company):
    from rest_framework.test import APIClient

    assert APIClient().get(URL).status_code == 401
    assert APIClient().put(URL, put_body(), format="json").status_code == 401


def test_first_read_creates_defaults(company, hr_admin, api):
    body = api(hr_admin).get(URL).json()
    assert body["visibility"] == "link_only"
    assert body["stageTemplate"] is None and body["formTemplate"] is None
    assert body["noTestSet"] is True
    assert RehireDefaults.objects.filter(company=company).count() == 1
    api(hr_admin).get(URL)
    assert RehireDefaults.objects.filter(company=company).count() == 1


def test_put_saves_logs_and_runs_twice(company, hr_admin, api):
    stage = StageTemplateFactory(company=company, name="Rehire flow")
    form = FormTemplateFactory(company=company, name="Short")
    client = api(hr_admin)
    first = client.put(URL, put_body(stage, form, "internal"), format="json")
    assert first.status_code == 200, first.content
    assert first.json()["stageTemplate"]["name"] == "Rehire flow"
    assert first.json()["visibility"] == "internal"
    row = RehireDefaults.objects.get(company=company)
    assert row.stage_template == stage and row.form_template == form
    ev = Event.objects.get(event_type="jobs.rehire_defaults.updated")
    assert ev.payload["before"]["visibility"] == "link_only"
    assert ev.payload["after"]["stage_template_id"] == str(stage.pk)
    again = client.put(URL, put_body(stage, form, "internal"), format="json")
    assert again.status_code == 200
    assert Event.objects.filter(event_type="jobs.rehire_defaults.updated").count() == 1
    assert RehireDefaults.objects.filter(company=company).count() == 1


def test_options_list_only_own_company_templates(company, other_company, hr_admin, api):
    StageTemplateFactory(company=company, name="Mine")
    StageTemplateFactory(company=other_company, name="Theirs")
    FormTemplateFactory(company=company, name="Mine form")
    FormTemplateFactory(company=other_company, name="Theirs form")
    FormTemplateFactory(company=company, name="A checklist", kind="checklist")
    opts = api(hr_admin).get(URL).json()["options"]
    assert [t["name"] for t in opts["stageTemplates"]] == ["Mine"]
    assert [t["name"] for t in opts["formTemplates"]] == ["Mine form"]


def test_other_company_template_ids_are_400(company, other_company, hr_admin, api):
    """SEC-V16-02: neither FK may point at another company's row."""
    foreign_stage = StageTemplateFactory(company=other_company)
    foreign_form = FormTemplateFactory(company=other_company)
    mine_form = FormTemplateFactory(company=company)
    client = api(hr_admin)
    r = client.put(URL, put_body(stage=foreign_stage), format="json")
    assert_problem(r, 400, "VALIDATION_ERROR")
    assert "stageTemplateId" in r.json()["fieldErrors"]
    r = client.put(URL, put_body(form=foreign_form), format="json")
    assert_problem(r, 400, "VALIDATION_ERROR")
    assert "formTemplateId" in r.json()["fieldErrors"]
    # a stage template id used as a form template id (and an unknown id) fail the same way
    r = client.put(
        URL,
        {"stageTemplateId": None, "formTemplateId": str(foreign_stage.pk), "visibility": "public"},
        format="json",
    )
    assert_problem(r, 400, "VALIDATION_ERROR")
    r = client.put(
        URL,
        {
            "stageTemplateId": "00000000-0000-0000-0000-000000000000",
            "formTemplateId": None,
            "visibility": "public",
        },
        format="json",
    )
    assert_problem(r, 400, "VALIDATION_ERROR")
    assert not RehireDefaults.objects.filter(company=company, stage_template__isnull=False).exists()
    assert not RehireDefaults.objects.filter(company=company, form_template__isnull=False).exists()
    assert client.put(URL, put_body(form=mine_form), format="json").status_code == 200


def test_checklist_template_is_refused_as_form(company, hr_admin, api):
    checklist = FormTemplateFactory(company=company, kind="checklist", name="Docs")
    assert_problem(
        api(hr_admin).put(URL, put_body(form=checklist), format="json"), 400, "VALIDATION_ERROR"
    )


def test_bad_visibility_and_unknown_fields(company, hr_admin, api):
    client = api(hr_admin)
    assert client.put(URL, put_body(visibility="everyone"), format="json").status_code == 400
    assert client.put(URL, {"visibility": "public"}, format="json").status_code == 400
    # mass assignment: an extra key (company) is ignored, the row stays the caller's own
    body = {**put_body(), "company": "00000000-0000-0000-0000-000000000000", "id": "x"}
    assert client.put(URL, body, format="json").status_code == 200
    assert RehireDefaults.objects.get().company == company


def test_stale_write_is_409(company, hr_admin, api):
    client = api(hr_admin)
    first = client.get(URL).json()["updatedAt"]
    client.put(URL, put_body(visibility="public"), format="json")
    resp = client.put(
        URL, {**put_body(visibility="internal"), "expectedUpdatedAt": first}, format="json"
    )
    assert resp.status_code == 409


# --- standard short form --------------------------------------------------------------------


def test_standard_form_is_created_once_and_selected(company, hr_admin, api):
    client = api(hr_admin)
    first = client.post(STD, {}, format="json")
    assert first.status_code == 201, first.content
    assert first.json()["formTemplate"]["name"] == "Rehire - short form"
    second = client.post(STD, {}, format="json")
    assert second.status_code == 200
    assert FormTemplate.objects.filter(company=company, name="Rehire - short form").count() == 1
    row = RehireDefaults.objects.get(company=company)
    assert row.form_template.name == "Rehire - short form"
    schema = row.form_template.schema
    labels = [q["label"] for q in schema["sections"][0]["items"]]
    assert "Former employee ID" in labels and "Notice period" in labels
    # the template is a valid, publishable application form
    from apps.forms import drafts

    assert drafts.problems(schema, kind="application") == []


def test_standard_form_reselects_after_another_choice(company, hr_admin, api):
    client = api(hr_admin)
    client.post(STD, {}, format="json")
    other = FormTemplateFactory(company=company, name="Other")
    client.put(URL, put_body(form=other), format="json")
    again = client.post(STD, {}, format="json")
    assert (
        again.status_code == 200 and again.json()["formTemplate"]["name"] == "Rehire - short form"
    )
    assert FormTemplate.objects.filter(company=company, name="Rehire - short form").count() == 1


def test_standard_form_does_not_touch_other_company(company, other_company, hr_admin, api):
    api(hr_admin).post(STD, {}, format="json")
    assert not FormTemplate.objects.filter(company=other_company).exists()
    assert not RehireDefaults.objects.filter(company=other_company).exists()


# --- eligible requisitions ------------------------------------------------------------------


def test_eligible_requisitions_carry_reason(company, department, hr_admin, api):
    rehire = rehire_req(company, department)
    new_role = RequisitionFactory(company=company, department=department)
    rows = {
        r["id"]: r for r in api(hr_admin).get(f"{JOBS}/eligible-requisitions").json()["results"]
    }
    assert rows[str(rehire.pk)]["reason"] == "rehire"
    assert rows[str(new_role.pk)]["reason"] == "new_role"


# --- create hooks ---------------------------------------------------------------------------


def test_rehire_job_gets_the_defaults(company, department, hr_admin, api):
    stage = StageTemplateFactory(company=company, name="Rehire flow")
    form = FormTemplateFactory(company=company, name="Short")
    api(hr_admin).put(URL, put_body(stage, form, "link_only"), format="json")
    req = rehire_req(company, department)
    resp = api(hr_admin).post(JOBS, {"requisitionId": str(req.pk)}, format="json")
    assert resp.status_code == 201, resp.content
    job = JobPost.objects.get(pk=resp.json()["id"])
    assert job.visibility == "link_only" and job.stage_template == stage
    assert Form.objects.get(job_post=job).draft_schema["sections"][0]["id"] == "sdefault"
    assert not Assessment.objects.filter(job_post=job).exists()  # no test set, ever
    ev = Event.objects.get(event_type="jobs.job.rehire_defaults_applied")
    assert ev.payload["after"]["stage_template_id"] == str(stage.pk)
    assert_event("forms.form.rehire_default_applied", subject=Form.objects.get(job_post=job))
    assert resp.json()["visibility"] == "link_only"


def test_rehire_job_without_settings_row_is_link_only(company, department, hr_admin, api):
    req = rehire_req(company, department)
    job = JobPost.objects.get(
        pk=api(hr_admin).post(JOBS, {"requisitionId": str(req.pk)}, format="json").json()["id"]
    )
    assert job.visibility == "link_only" and job.stage_template is None
    assert not Form.objects.filter(job_post=job).exists()  # default block on first open
    assert not RehireDefaults.objects.exists()  # creating a job does not write settings


def test_chosen_visibility_is_applied(company, department, hr_admin, api):
    api(hr_admin).put(URL, put_body(visibility="internal"), format="json")
    req = rehire_req(company, department)
    job = JobPost.objects.get(
        pk=api(hr_admin).post(JOBS, {"requisitionId": str(req.pk)}, format="json").json()["id"]
    )
    assert job.visibility == "internal"


def test_non_rehire_job_is_untouched(company, department, hr_admin, api):
    stage = StageTemplateFactory(company=company)
    form = FormTemplateFactory(company=company)
    api(hr_admin).put(URL, put_body(stage, form, "link_only"), format="json")
    req = RequisitionFactory(company=company, department=department)
    job = JobPost.objects.get(
        pk=api(hr_admin).post(JOBS, {"requisitionId": str(req.pk)}, format="json").json()["id"]
    )
    assert job.visibility == "public" and job.stage_template is None
    assert not Form.objects.filter(job_post=job).exists()
    assert not Event.objects.filter(event_type="jobs.job.rehire_defaults_applied").exists()


def test_removed_stage_template_falls_back(company, department, hr_admin, api):
    stage = StageTemplateFactory(company=company)
    api(hr_admin).put(URL, put_body(stage), format="json")
    stage.delete()  # SET_NULL on the defaults row
    req = rehire_req(company, department)
    job = JobPost.objects.get(
        pk=api(hr_admin).post(JOBS, {"requisitionId": str(req.pk)}, format="json").json()["id"]
    )
    assert job.stage_template is None and job.visibility == "link_only"


def test_foreign_template_in_row_is_never_applied(
    company, other_company, department, hr_admin, ctx_for
):
    """Defence in depth: even if a bad row existed, another company's template is skipped."""
    foreign_stage = StageTemplateFactory(company=other_company)
    foreign_form = FormTemplateFactory(company=other_company)
    RehireDefaults.objects.create(
        company=company, stage_template=foreign_stage, form_template=foreign_form
    )
    req = rehire_req(company, department)
    job = create_job(ctx_for(hr_admin, company), requisition_id=req.pk)
    assert job.stage_template is None
    assert not Form.objects.filter(job_post=job).exists()


def test_hooks_run_twice_change_nothing(company, department, hr_admin, api, ctx_for):
    stage = StageTemplateFactory(company=company)
    form = FormTemplateFactory(company=company)
    api(hr_admin).put(URL, put_body(stage, form), format="json")
    req = rehire_req(company, department)
    job = create_job(ctx_for(hr_admin, company), requisition_id=req.pk)
    events = Event.objects.count()
    forms_before = Form.objects.filter(job_post=job).first().draft_schema
    for _name, hook in registries.job_create_hooks.items():
        hook(job=job, requisition=req, ctx=ctx_for(hr_admin, company), request=None)
    assert Event.objects.count() == events
    assert Form.objects.filter(job_post=job).count() == 1
    assert Form.objects.get(job_post=job).draft_schema == forms_before


def test_failing_hook_rolls_back_the_job(company, department, hr_admin, ctx_for):
    req = rehire_req(company, department)
    saved = dict(registries.job_create_hooks._items)

    def boom(**_kwargs):
        raise RuntimeError("boom")

    registries.job_create_hooks.register("boom", boom)
    try:
        with pytest.raises(RuntimeError):
            create_job(ctx_for(hr_admin, company), requisition_id=req.pk)
    finally:
        registries.job_create_hooks._items.clear()
        registries.job_create_hooks._items.update(saved)
    assert not JobPost.objects.exists()


def test_hooks_are_registered():
    assert {"jobs", "forms"} <= set(registries.job_create_hooks.names())
