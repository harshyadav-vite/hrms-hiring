"""Document checklist API, templates, readiness and clone hooks (U13 C3)."""

import copy

import pytest

from apps.applications.factories import ApplicationFactory
from apps.documents import selectors
from apps.documents.factories import (
    ChecklistTemplateFactory,
    DocumentChecklistFactory,
    DocumentRequestFactory,
    checklist_schema,
)
from apps.documents.models import ChecklistTemplate, DocumentChecklist
from apps.forms.engine import default_application_schema
from apps.forms.models import Form
from apps.jobs.factories import JobPostFactory
from apps.jobs.kernel import job_readiness_missing, run_clone_hooks
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc"


@pytest.fixture
def job(company, department):
    return JobPostFactory(company=company, requisition__department=department, state="draft")


def url(job):
    return f"{BASE}/jobs/{job.pk}/document-checklist"


def item(qid="qaadhaar1", label="Aadhaar", **extra):
    base = {
        "id": qid,
        "type": "file",
        "label": label,
        "required": True,
        "pii": "pii",
        "validation": {"accept": ["pdf", "jpg"], "maxSizeMb": 5, "maxFiles": 1},
    }
    base.update(extra)
    return base


def schema_with(*items, title="Identity", section_id="sidentity1"):
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [{"id": section_id, "title": title, "items": list(items)}],
    }


# --- the job's checklist ------------------------------------------------------------------------


def test_a_job_without_a_checklist_returns_an_empty_one_and_creates_nothing(api, hr_admin, job):
    body = api(hr_admin).get(url(job)).json()
    assert body["schema"]["kind"] == "checklist" and body["schema"]["sections"] == []
    assert body["versionNo"] is None and body["itemCount"] == 0 and body["hasRequests"] is False
    assert DocumentChecklist.objects.count() == 0


def test_save_creates_version_one_then_edits_in_place(api, hr_admin, job):
    client = api(hr_admin)
    first = client.put(url(job), {"schema": schema_with(item())}, format="json")
    assert first.status_code == 200, first.content
    body = first.json()
    assert body["versionNo"] == 1 and body["itemCount"] == 1 and body["problems"] == []
    second = client.put(
        url(job),
        {
            "schema": schema_with(item(), item("qpan00001", "PAN")),
            "expectedUpdatedAt": body["updatedAt"],
        },
        format="json",
    )
    assert second.status_code == 200 and second.json()["versionNo"] == 1
    assert DocumentChecklist.objects.filter(job_post=job).count() == 1
    assert selectors.job_checklist(job).schema["sections"][0]["items"][1]["label"] == "PAN"
    # the second save is an in-place autosave right after the first: one event (AS-174)
    assert Event.objects.filter(event_type="documents.checklist.saved").count() == 1


def test_the_same_save_twice_changes_nothing(api, hr_admin, job):
    client = api(hr_admin)
    body = {"schema": schema_with(item())}
    one = client.put(url(job), body, format="json", HTTP_IDEMPOTENCY_KEY="u13-check-00001")
    replay = client.put(url(job), body, format="json", HTTP_IDEMPOTENCY_KEY="u13-check-00001")
    again = client.put(url(job), body, format="json")  # a new key, same content
    assert one.status_code == replay.status_code == again.status_code == 200
    assert one.json() == replay.json()
    assert again.json()["updatedAt"] == one.json()["updatedAt"]
    assert DocumentChecklist.objects.count() == 1
    assert Event.objects.filter(event_type="documents.checklist.saved").count() == 1


def test_after_a_request_exists_each_change_is_a_new_version(api, hr_admin, job):
    client = api(hr_admin)
    client.put(url(job), {"schema": schema_with(item())}, format="json")
    app = ApplicationFactory(job_post=job, stage="documents")
    DocumentRequestFactory(application=app, snapshot=selectors.job_checklist(job).schema)
    assert client.get(url(job)).json()["hasRequests"] is True
    body = client.put(
        url(job), {"schema": schema_with(item(), item("qpan00001", "PAN"))}, format="json"
    ).json()
    assert body["versionNo"] == 2
    versions = DocumentChecklist.objects.filter(job_post=job).order_by("version_no")
    assert [v.version_no for v in versions] == [1, 2]
    assert len(versions[0].schema["sections"][0]["items"]) == 1  # what the request was sent
    assert selectors.job_checklist(job).version_no == 2
    # the same body again does not mint version 3
    assert (
        client.put(
            url(job), {"schema": schema_with(item(), item("qpan00001", "PAN"))}, format="json"
        ).json()["versionNo"]
        == 2
    )


def test_stale_write_is_refused(api, hr_admin, job):
    client = api(hr_admin)
    first = client.put(url(job), {"schema": schema_with(item())}, format="json").json()
    client.put(url(job), {"schema": schema_with(item(), item("qpan00001", "PAN"))}, format="json")
    stale = client.put(
        url(job),
        {"schema": schema_with(item(label="Other")), "expectedUpdatedAt": first["updatedAt"]},
        format="json",
    )
    assert_problem(stale, 409, "STALE_WRITE")


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(
            {
                "id": "qnotes001",
                "type": "paragraph",
                "label": "Notes",
                "required": False,
                "pii": "none",
            },
            id="paragraph",
        ),
        pytest.param(
            {"id": "qnumber01", "type": "number", "label": "N", "required": False, "pii": "none"},
            id="number",
        ),
        pytest.param(
            item(validation={"accept": ["pdf"], "maxSizeMb": 11, "maxFiles": 1}), id="size-11"
        ),
        pytest.param(
            item(validation={"accept": ["pdf"], "maxSizeMb": 5, "maxFiles": 11}), id="files-11"
        ),
        pytest.param(item(qid="q_aadhaar"), id="underscore-id"),
        pytest.param(item(knockout={"op": "is_answered", "label": "x"}), id="knockout"),
    ],
)
def test_a_checklist_the_engine_refuses_is_not_saved(api, hr_admin, job, bad):
    resp = api(hr_admin).put(url(job), {"schema": schema_with(bad)}, format="json")
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert any(path.startswith("sections[0].items[0]") for path in body["fieldErrors"])
    assert DocumentChecklist.objects.count() == 0


def test_a_form_schema_is_not_a_checklist(api, hr_admin, job):
    resp = api(hr_admin).put(
        url(job), {"schema": default_application_schema("Declaration")}, format="json"
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_blank_labels_are_saved_and_reported(api, hr_admin, job):
    resp = api(hr_admin).put(url(job), {"schema": schema_with(item(label=""))}, format="json")
    assert resp.status_code == 200
    assert resp.json()["problems"]


def test_archived_job_is_read_only(api, hr_admin, company, department):
    job = JobPostFactory(company=company, requisition__department=department, state="archived")
    resp = api(hr_admin).put(url(job), {"schema": schema_with(item())}, format="json")
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")


def test_permission_matrix(api, job, hr_admin, recruiter, hiring_manager, panel_user, outsider):
    # checklists.manage: HR admin and hiring manager only
    for method, data in (("get", None), ("put", {"schema": schema_with(item())})):
        assert_permission_matrix(
            url(job), method, allowed=[hr_admin, hiring_manager],
            denied=[recruiter, panel_user, outsider],
            data_factory=(lambda u, d=data: d) if data else None,
        )  # fmt: skip
    assert_other_company_denied(api(outsider), "get", url(job))


def test_a_hiring_manager_sees_only_their_departments_jobs(api, company, make_user, job):
    from apps.masters.models import Department

    other = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = make_user(company=company, roles=["hiring_manager"], departments=[other])
    assert_problem(api(hm).get(url(job)), 404, "NOT_FOUND")


# --- templates ----------------------------------------------------------------------------------


def test_template_crud(api, hr_admin, company):
    client = api(hr_admin)
    created = client.post(
        f"{BASE}/checklist-templates",
        {"name": "Joining kit", "schema": schema_with(item())},
        format="json",
    )
    assert created.status_code == 201, created.content
    tid = created.json()["id"]
    assert ChecklistTemplate.objects.get(pk=tid).company == company
    assert [r["name"] for r in client.get(f"{BASE}/checklist-templates").json()["results"]] == [
        "Joining kit"
    ]
    detail = client.get(f"{BASE}/checklist-templates/{tid}").json()
    assert detail["schema"]["sections"][0]["items"][0]["label"] == "Aadhaar"
    patched = client.patch(
        f"{BASE}/checklist-templates/{tid}",
        {
            "name": "Joining kit v2",
            "schema": schema_with(item(), item("qpan00001", "PAN")),
            "expectedUpdatedAt": detail["updatedAt"],
        },
        format="json",
    )
    assert patched.status_code == 200 and patched.json()["name"] == "Joining kit v2"
    assert patched.json()["items"] == 2
    assert client.delete(f"{BASE}/checklist-templates/{tid}").status_code == 204
    assert ChecklistTemplate.objects.count() == 0
    assert_problem(client.get(f"{BASE}/checklist-templates/{tid}"), 404, "NOT_FOUND")
    for kind in ("created", "updated", "deleted"):
        assert_event(f"documents.checklisttemplate.{kind}")


def test_template_name_is_unique_per_company_and_save_replays(api, hr_admin):
    client = api(hr_admin)
    body = {"name": "Joining kit", "schema": schema_with(item())}
    one = client.post(
        f"{BASE}/checklist-templates", body, format="json", HTTP_IDEMPOTENCY_KEY="u13-ctmpl-0001"
    )
    replay = client.post(
        f"{BASE}/checklist-templates", body, format="json", HTTP_IDEMPOTENCY_KEY="u13-ctmpl-0001"
    )
    assert one.status_code == replay.status_code == 201 and one.json() == replay.json()
    clash = client.post(
        f"{BASE}/checklist-templates", {**body, "name": " JOINING kit "}, format="json"
    )
    assert_problem(clash, 409, "CONFLICT")
    other = client.post(f"{BASE}/checklist-templates", {**body, "name": "Other"}, format="json")
    assert other.status_code == 201
    renamed = client.patch(
        f"{BASE}/checklist-templates/{other.json()['id']}", {"name": "joining kit"}, format="json"
    )
    assert_problem(renamed, 409, "CONFLICT")
    assert ChecklistTemplate.objects.count() == 2


def test_template_refuses_what_a_checklist_refuses(api, hr_admin):
    bad = {"id": "qnotes001", "type": "paragraph", "label": "N", "required": False, "pii": "none"}
    resp = api(hr_admin).post(
        f"{BASE}/checklist-templates", {"name": "Bad", "schema": schema_with(bad)}, format="json"
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")
    blank = api(hr_admin).post(
        f"{BASE}/checklist-templates", {"name": " ", "schema": schema_with(item())}, format="json"
    )
    assert "name" in assert_problem(blank, 400, "VALIDATION_ERROR")["fieldErrors"]


def test_templates_are_per_company(api, hr_admin, other_company):
    theirs = ChecklistTemplateFactory(company=other_company, name="Theirs")
    client = api(hr_admin)
    assert client.get(f"{BASE}/checklist-templates").json()["results"] == []
    for method in ("get", "delete"):
        assert_problem(
            getattr(client, method)(f"{BASE}/checklist-templates/{theirs.pk}"), 404, "NOT_FOUND"
        )
    assert_problem(
        client.patch(f"{BASE}/checklist-templates/{theirs.pk}", {"name": "x"}, format="json"),
        404,
        "NOT_FOUND",
    )
    assert ChecklistTemplate.objects.filter(pk=theirs.pk).exists()


def test_template_permission_matrix(
    api, hr_admin, recruiter, hiring_manager, panel_user, outsider, company
):
    tmpl = ChecklistTemplateFactory(company=company)
    allowed, denied = [hr_admin, hiring_manager], [recruiter, panel_user, outsider]
    assert_permission_matrix(f"{BASE}/checklist-templates", "get", allowed=allowed, denied=denied)
    assert_permission_matrix(
        f"{BASE}/checklist-templates", "post", allowed=allowed, denied=denied,
        data_factory=lambda u: {"name": f"T {u.pk}", "schema": checklist_schema()},
    )  # fmt: skip
    one = f"{BASE}/checklist-templates/{tmpl.pk}"
    assert_permission_matrix(one, "get", allowed=allowed, denied=denied)
    assert_permission_matrix(
        one, "patch", allowed=[], denied=denied, data_factory=lambda u: {"name": "x"}
    )
    assert_permission_matrix(one, "delete", allowed=[], denied=denied)
    assert_other_company_denied(api(outsider), "get", one)


# --- readiness and clone hooks ------------------------------------------------------------------


def test_readiness_says_checklist_missing_until_it_has_an_item(job, api, hr_admin):
    assert "CHECKLIST_MISSING" in job_readiness_missing(job)
    client = api(hr_admin)
    client.put(url(job), {"schema": schema_with()}, format="json")  # saved but empty
    assert "CHECKLIST_MISSING" in job_readiness_missing(job)
    client.put(url(job), {"schema": schema_with(item())}, format="json")
    missing = job_readiness_missing(job)
    assert "CHECKLIST_MISSING" not in missing and "CHECKLIST_INVALID" not in missing


def test_readiness_flags_an_unfinished_item(job, api, hr_admin):
    api(hr_admin).put(url(job), {"schema": schema_with(item(label=""))}, format="json")
    missing = job_readiness_missing(job)
    assert "CHECKLIST_INVALID" in missing and "CHECKLIST_MISSING" not in missing


def test_clone_copies_the_form_draft_and_the_checklist_but_not_versions(
    api, hr_admin, job, company, department, ctx_for
):
    client = api(hr_admin)
    draft = client.get(f"{BASE}/jobs/{job.pk}/form/draft").json()["schema"]
    draft = copy.deepcopy(draft)
    draft["sections"].append(
        {
            "id": "sextra1",
            "title": "More",
            "items": [
                {
                    "id": "qnotice1",
                    "type": "short_text",
                    "label": "Notice",
                    "required": False,
                    "pii": "none",
                }
            ],
        }
    )
    assert (
        client.put(f"{BASE}/jobs/{job.pk}/form/draft", {"schema": draft}, format="json").status_code
        == 200
    )
    assert client.post(f"{BASE}/jobs/{job.pk}/form/publish").status_code == 201
    client.put(url(job), {"schema": schema_with(item())}, format="json")
    clone = JobPostFactory(company=company, requisition__department=department, state="draft")
    run_clone_hooks(source_job=job, new_job=clone, ctx=ctx_for(hr_admin, company))
    new_form = Form.objects.get(job_post=clone)
    assert new_form.draft_schema["sections"][1]["items"][0]["id"] == "qnotice1"
    assert new_form.versions.count() == 0
    copied = selectors.job_checklist(clone)
    assert copied.version_no == 1
    assert copied.schema == selectors.job_checklist(job).schema
    assert DocumentChecklist.objects.filter(job_post=job).count() == 1  # the source is untouched
    assert "CHECKLIST_MISSING" not in job_readiness_missing(clone)
    assert_event("forms.job.cloned")
    assert_event("documents.checklist.cloned")


def test_clone_of_a_job_without_form_or_checklist_copies_nothing(
    job, company, department, hr_admin, ctx_for
):
    clone = JobPostFactory(company=company, requisition__department=department)
    run_clone_hooks(source_job=job, new_job=clone, ctx=ctx_for(hr_admin, company))
    assert not Form.objects.filter(job_post=clone).exists()
    assert selectors.job_checklist(clone) is None
    assert DocumentChecklistFactory._meta.model.objects.filter(job_post=clone).count() == 0
