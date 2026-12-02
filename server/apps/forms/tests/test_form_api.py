"""Forms API: draft, publish, versions, templates (U13 C1)."""

import copy

import pytest
from django.db import DatabaseError, connection, transaction

from apps.forms.engine import default_application_schema
from apps.forms.models import Form, FormTemplate, FormVersion
from apps.forms.selectors import published_version
from apps.jobs.factories import JobPostFactory
from apps.jobs.models import JobReview
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc"


def application_schema():
    return default_application_schema("Declaration text.")


@pytest.fixture
def job(company, department):
    return JobPostFactory(company=company, requisition__department=department, state="draft")


def url(job, tail="form/draft"):
    return f"{BASE}/jobs/{job.pk}/{tail}"


def question(qid="qnotice1", label="Notice period", **extra):
    base = {
        "id": qid,
        "type": "short_text",
        "label": label,
        "required": False,
        "pii": "none",
        "validation": {"maxLength": 500},
    }
    base.update(extra)
    return base


def with_extra(draft_schema, *questions, title="More about you", section_id="sextra1"):
    schema = copy.deepcopy(draft_schema)
    schema["sections"].append({"id": section_id, "title": title, "items": list(questions)})
    return schema


def open_draft(client, job):
    resp = client.get(url(job))
    assert resp.status_code == 200, resp.content
    return resp.json()


def save(client, job, schema, **extra):
    return client.put(url(job), {"schema": schema, **extra}, format="json")


# --- first open ---------------------------------------------------------------------------------


def test_first_open_creates_the_default_block_with_the_company_declaration(
    api, hr_admin, job, company
):
    company.declaration_text = "I confirm everything here is true."
    company.save()
    body = open_draft(api(hr_admin), job)
    assert body["schema"]["kind"] == "application"
    first = body["schema"]["sections"][0]
    assert first["id"] == "sdefault"
    assert [q["id"] for q in first["items"]] == [
        "qfullname",
        "qemail",
        "qphone",
        "qresume",
        "qdeclaration",
    ]
    assert first["items"][4]["label"] == "I confirm everything here is true."
    assert body["latestVersion"] is None and body["nextVersionNo"] == 1
    assert body["unpublishedChanges"] is True
    assert body["problems"] == []
    assert Form.objects.filter(job_post=job).count() == 1
    assert_event("forms.form.created")
    open_draft(api(hr_admin), job)  # opening again does not create a second form
    assert Form.objects.filter(job_post=job).count() == 1


# --- saving -------------------------------------------------------------------------------------


def test_save_stores_the_draft_and_records_an_event(api, hr_admin, job):
    client = api(hr_admin)
    draft = open_draft(client, job)
    schema = with_extra(draft["schema"], question())
    resp = save(client, job, schema, expectedUpdatedAt=draft["updatedAt"])
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["schema"]["sections"][1]["items"][0]["label"] == "Notice period"
    assert Form.objects.get(job_post=job).draft_schema == body["schema"]
    assert open_draft(client, job)["schema"] == body["schema"]
    event = Event.objects.get(event_type="forms.form.draft_saved")
    assert event.payload["after"]["questions"] == 6 and event.payload["before"]["questions"] == 5


def test_saving_the_same_draft_again_writes_nothing(api, hr_admin, job):
    client = api(hr_admin)
    draft = open_draft(client, job)
    schema = with_extra(draft["schema"], question())
    first = save(client, job, schema).json()
    second = save(client, job, schema).json()
    assert second["updatedAt"] == first["updatedAt"]
    assert Event.objects.filter(event_type="forms.form.draft_saved").count() == 1


def test_stale_write_is_refused(api, hr_admin, job):
    client = api(hr_admin)
    draft = open_draft(client, job)
    schema = with_extra(draft["schema"], question())
    assert save(client, job, schema, expectedUpdatedAt=draft["updatedAt"]).status_code == 200
    again = save(
        client, job, with_extra(draft["schema"], question(label="Other")),
        expectedUpdatedAt=draft["updatedAt"],
    )  # fmt: skip
    assert_problem(again, 409, "STALE_WRITE")


def test_an_id_with_an_underscore_is_refused_with_the_schema_path(api, hr_admin, job):
    client = api(hr_admin)
    schema = with_extra(open_draft(client, job)["schema"], question(qid="q_notice"))
    body = assert_problem(save(client, job, schema), 400, "VALIDATION_ERROR")
    assert "sections[1].items[0].id" in body["fieldErrors"]
    assert Form.objects.get(job_post=job).draft_schema["sections"][1:] == []


def test_a_checklist_schema_cannot_be_saved_as_a_form(api, hr_admin, job):
    client = api(hr_admin)
    schema = open_draft(client, job)["schema"]
    schema["kind"] = "checklist"
    assert_problem(save(client, job, schema), 400, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(lambda s: s["sections"][0]["items"].pop(1), id="remove-email"),
        pytest.param(
            lambda s: s["sections"][0]["items"][2].update(required=False), id="optional-phone"
        ),
        pytest.param(
            lambda s: s["sections"][0]["items"][3]["validation"].update(maxSizeMb=9),
            id="resume-size",
        ),
        pytest.param(lambda s: s["sections"][0].update(title="Hi"), id="section-title"),
        pytest.param(lambda s: s["sections"].pop(0), id="remove-block"),
        pytest.param(lambda s: s["sections"][0]["items"][0].update(label="Name"), id="rename-name"),
    ],
)
def test_locked_block_edit_is_refused(api, hr_admin, job, edit):
    client = api(hr_admin)
    schema = open_draft(client, job)["schema"]
    edit(schema)
    body = assert_problem(save(client, job, schema), 400, "VALIDATION_ERROR")
    assert any(path.startswith("sections[0]") for path in body["fieldErrors"])


def test_declaration_wording_is_put_back_to_the_company_text(api, hr_admin, job, company):
    client = api(hr_admin)
    schema = open_draft(client, job)["schema"]
    schema["sections"][0]["items"][4]["label"] = "My own wording"
    body = save(client, job, schema).json()
    assert body["schema"]["sections"][0]["items"][4]["label"] == company.declaration_text
    assert body["notices"]


def test_extra_questions_may_follow_the_block_in_sdefault(api, hr_admin, job):
    client = api(hr_admin)
    schema = open_draft(client, job)["schema"]
    schema["sections"][0]["items"].append(question())
    assert save(client, job, schema).status_code == 200


def test_a_draft_may_hold_unfinished_work_but_cannot_be_published(api, hr_admin, job):
    client = api(hr_admin)
    schema = with_extra(
        open_draft(client, job)["schema"],
        question(label=""),  # blank label
        question(qid="qchoice01", label="Pick", type="dropdown", options=[]),
    )
    schema["sections"][1]["title"] = ""
    body = save(client, job, schema).json()
    codes = {p["code"] for p in body["problems"]}
    assert codes  # the builder shows these
    assert_problem(client.post(url(job, "form/publish")), 400, "VALIDATION_ERROR")
    assert not FormVersion.objects.exists()


def test_archived_job_cannot_be_edited(api, hr_admin, company, department):
    job = JobPostFactory(company=company, requisition__department=department, state="archived")
    client = api(hr_admin)
    assert client.get(url(job)).status_code == 200
    resp = save(client, job, client.get(url(job)).json()["schema"])
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")


# --- publish and versions -----------------------------------------------------------------------


def publish(client, job):
    return client.post(url(job, "form/publish"))


def test_publish_creates_version_one_and_the_same_draft_twice_is_a_conflict(api, hr_admin, job):
    client = api(hr_admin)
    save(client, job, with_extra(open_draft(client, job)["schema"], question()))
    first = publish(client, job)
    assert first.status_code == 201, first.content
    assert first.json()["versionNo"] == 1 and first.json()["reReview"] is False
    version = published_version(job)
    assert version.version_no == 1 and version.schema["sections"][1]["items"][0]["id"] == "qnotice1"
    second = publish(client, job)
    body = assert_problem(second, 409, "CONFLICT")
    assert body["detail"] == "No changes since version 1."
    assert FormVersion.objects.count() == 1
    assert_event("forms.form.published")


def test_edit_after_publish_gives_version_two_and_keeps_version_one(api, hr_admin, job):
    client = api(hr_admin)
    save(client, job, with_extra(open_draft(client, job)["schema"], question()))
    publish(client, job)
    v1_schema = copy.deepcopy(published_version(job).schema)
    draft = open_draft(client, job)
    assert draft["unpublishedChanges"] is False and draft["nextVersionNo"] == 2
    schema = copy.deepcopy(draft["schema"])
    schema["sections"][1]["items"].append(question(qid="qsecond01", label="Skills"))
    assert save(client, job, schema).status_code == 200
    assert open_draft(client, job)["unpublishedChanges"] is True
    assert publish(client, job).json()["versionNo"] == 2
    assert FormVersion.objects.get(form__job_post=job, version_no=1).schema == v1_schema
    assert published_version(job).version_no == 2


def test_a_used_version_cannot_be_changed_or_deleted(api, hr_admin, job):
    client = api(hr_admin)
    save(client, job, with_extra(open_draft(client, job)["schema"], question()))
    publish(client, job)
    version = published_version(job)
    FormVersion.mark_used(version.pk)
    version.refresh_from_db()
    assert version.used is True
    assert open_draft(client, job)["latestVersion"]["used"] is True
    with pytest.raises(DatabaseError), transaction.atomic():
        FormVersion.objects.filter(pk=version.pk).update(schema={"x": 1})
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM forms_formversion WHERE id = %s", [version.pk])
    # editing the draft and publishing leaves the used version alone and adds a new one
    schema = copy.deepcopy(open_draft(client, job)["schema"])
    schema["sections"][1]["items"].append(question(qid="qsecond01", label="Skills"))
    save(client, job, schema)
    assert publish(client, job).json()["versionNo"] == 2
    version.refresh_from_db()
    assert len(version.schema["sections"][1]["items"]) == 1


@pytest.mark.parametrize("state", ["approved", "published", "paused"])
def test_publish_sends_a_live_job_back_to_review(api, hr_admin, company, department, state):
    job = JobPostFactory(company=company, requisition__department=department, state=state)
    client = api(hr_admin)
    save(client, job, with_extra(open_draft(client, job)["schema"], question()))
    body = publish(client, job).json()
    assert body["reReview"] is True and body["jobState"] == "in_review"
    job.refresh_from_db()
    assert job.state == "in_review"
    assert JobReview.objects.filter(job_post=job, action="auto_returned").count() == 1
    # the same publish again changes nothing and does not review again
    assert_problem(publish(client, job), 409, "CONFLICT")
    assert JobReview.objects.filter(job_post=job, action="auto_returned").count() == 1


@pytest.mark.parametrize("state", ["draft", "in_review", "closed"])
def test_publish_leaves_other_states_alone(api, hr_admin, company, department, state):
    job = JobPostFactory(company=company, requisition__department=department, state=state)
    client = api(hr_admin)
    body = publish(client, job).json()
    assert body["reReview"] is False
    job.refresh_from_db()
    assert job.state == state
    assert not JobReview.objects.filter(job_post=job, action="auto_returned").exists()


def test_publish_and_save_replay_with_the_same_idempotency_key(api, hr_admin, job):
    client = api(hr_admin)
    schema = with_extra(open_draft(client, job)["schema"], question())
    first = client.put(
        url(job), {"schema": schema}, format="json", HTTP_IDEMPOTENCY_KEY="u13-save-0001"
    )
    again = client.put(
        url(job), {"schema": schema}, format="json", HTTP_IDEMPOTENCY_KEY="u13-save-0001"
    )
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    one = client.post(url(job, "form/publish"), HTTP_IDEMPOTENCY_KEY="u13-publish-0001")
    two = client.post(url(job, "form/publish"), HTTP_IDEMPOTENCY_KEY="u13-publish-0001")
    assert one.status_code == two.status_code == 201 and one.json() == two.json()
    assert FormVersion.objects.count() == 1


def test_company_declaration_change_is_applied_at_publish(api, hr_admin, job, company):
    client = api(hr_admin)
    open_draft(client, job)
    company.declaration_text = "New company wording."
    company.save()
    publish(client, job)
    items = published_version(job).schema["sections"][0]["items"]
    assert items[4]["label"] == "New company wording."


# --- permissions --------------------------------------------------------------------------------


def test_permission_matrix(api, job, hr_admin, recruiter, hiring_manager, panel_user, outsider):
    allowed = [hr_admin, recruiter, hiring_manager]
    denied = [panel_user, outsider]
    schema = application_schema()
    for method, tail, data in (
        ("get", "form/draft", None),
        ("put", "form/draft", {"schema": schema}),
        ("post", "form/publish", None),
        (
            "post",
            "form/draft/from-template",
            {"templateId": "0190f8a0-0000-7000-8000-000000000000"},
        ),
    ):
        assert_permission_matrix(
            url(job, tail), method, allowed=allowed, denied=denied,
            data_factory=(lambda u, d=data: d) if data else None,
        )  # fmt: skip
    assert_other_company_denied(api(outsider), "get", url(job))


def test_panel_member_on_the_job_still_cannot_edit_the_form(api, company, department, panel_user):
    job = JobPostFactory(company=company, requisition__department=department, panel=[panel_user])
    resp = api(panel_user).get(url(job))
    assert_problem(resp, 403, "FORBIDDEN")


def test_hiring_manager_of_another_department_gets_404(api, company, make_user, job):
    from apps.masters.models import Department

    other = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = make_user(company=company, roles=["hiring_manager"], departments=[other])
    assert_problem(api(hm).get(url(job)), 404, "NOT_FOUND")


def test_unknown_job_is_404(api, hr_admin):
    resp = api(hr_admin).get(f"{BASE}/jobs/0190f8a0-0000-7000-8000-000000000000/form/draft")
    assert_problem(resp, 404, "NOT_FOUND")


# --- templates ----------------------------------------------------------------------------------


def test_save_the_draft_as_a_template_and_list_and_get_it(api, hr_admin, job, company):
    client = api(hr_admin)
    schema = with_extra(open_draft(client, job)["schema"], question())
    created = client.post(
        f"{BASE}/form-templates", {"name": "Audit hiring", "schema": schema}, format="json"
    )
    assert created.status_code == 201, created.content
    tid = created.json()["id"]
    assert created.json()["name"] == "Audit hiring" and created.json()["questions"] == 6
    listing = client.get(f"{BASE}/form-templates").json()
    assert [r["name"] for r in listing["results"]] == ["Audit hiring"]
    detail = client.get(f"{BASE}/form-templates/{tid}").json()
    assert detail["schema"]["sections"][1]["items"][0]["label"] == "Notice period"
    assert FormTemplate.objects.get(pk=tid).company == company
    assert_event("forms.formtemplate.created")


def test_template_name_is_unique_per_company(api, hr_admin, job):
    client = api(hr_admin)
    schema = open_draft(client, job)["schema"]
    body = {"name": "Standard", "schema": schema}
    assert client.post(f"{BASE}/form-templates", body, format="json").status_code == 201
    again = client.post(f"{BASE}/form-templates", {**body, "name": "  standard "}, format="json")
    assert_problem(again, 409, "CONFLICT")
    assert FormTemplate.objects.count() == 1


def test_template_save_replays_with_the_same_key(api, hr_admin, job):
    client = api(hr_admin)
    body = {"name": "Standard", "schema": open_draft(client, job)["schema"]}
    one = client.post(
        f"{BASE}/form-templates", body, format="json", HTTP_IDEMPOTENCY_KEY="u13-tmpl-00001"
    )
    two = client.post(
        f"{BASE}/form-templates", body, format="json", HTTP_IDEMPOTENCY_KEY="u13-tmpl-00001"
    )
    assert one.status_code == two.status_code == 201 and one.json() == two.json()
    assert FormTemplate.objects.count() == 1


def test_template_needs_a_name_and_a_valid_schema(api, hr_admin, job):
    client = api(hr_admin)
    schema = open_draft(client, job)["schema"]
    blank = client.post(f"{BASE}/form-templates", {"name": "  ", "schema": schema}, format="json")
    assert "name" in assert_problem(blank, 400, "VALIDATION_ERROR")["fieldErrors"]
    bad = with_extra(schema, question(qid="q_bad"))
    assert_problem(
        client.post(f"{BASE}/form-templates", {"name": "X", "schema": bad}, format="json"),
        400,
        "VALIDATION_ERROR",
    )


def test_start_a_draft_from_a_template_reapplies_the_default_block(api, hr_admin, job, company):
    client = api(hr_admin)
    tmpl = FormTemplate.objects.create(
        company=company,
        name="Old",
        kind="application",
        schema=with_extra(application_schema(), question(qid="qfromtmpl", label="From template")),
    )
    resp = client.post(
        url(job, "form/draft/from-template"), {"templateId": str(tmpl.pk)}, format="json"
    )
    assert resp.status_code == 200, resp.content
    sections = resp.json()["schema"]["sections"]
    assert sections[0]["id"] == "sdefault"
    assert (
        sections[0]["items"][4]["label"] == company.declaration_text
    )  # company text, not the template's
    assert sections[1]["items"][0]["id"] == "qfromtmpl"
    assert_event("forms.form.draft_from_template")


def test_templates_of_another_company_are_invisible(api, hr_admin, job, other_company, outsider):
    other_tmpl = FormTemplate.objects.create(
        company=other_company, name="Theirs", kind="application", schema=application_schema()
    )
    client = api(hr_admin)
    assert client.get(f"{BASE}/form-templates").json()["results"] == []
    assert_problem(client.get(f"{BASE}/form-templates/{other_tmpl.pk}"), 404, "NOT_FOUND")
    resp = client.post(
        url(job, "form/draft/from-template"), {"templateId": str(other_tmpl.pk)}, format="json"
    )
    assert_problem(resp, 404, "NOT_FOUND")


def test_template_permission_matrix(
    api, job, hr_admin, recruiter, hiring_manager, panel_user, outsider
):
    tmpl = FormTemplate.objects.create(
        company=job.company, name="T", kind="application", schema=application_schema()
    )
    allowed = [hr_admin, recruiter, hiring_manager]
    assert_permission_matrix(
        f"{BASE}/form-templates", "get", allowed=allowed, denied=[panel_user, outsider]
    )
    assert_permission_matrix(
        f"{BASE}/form-templates/{tmpl.pk}", "get", allowed=allowed, denied=[panel_user, outsider]
    )
    assert_permission_matrix(
        f"{BASE}/form-templates", "post", allowed=allowed, denied=[panel_user, outsider],
        data_factory=lambda u: {"name": f"N {u.pk}", "schema": application_schema()},
    )  # fmt: skip
    assert_other_company_denied(api(outsider), "get", f"{BASE}/form-templates/{tmpl.pk}")
