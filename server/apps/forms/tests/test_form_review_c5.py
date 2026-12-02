"""Review round C5 for the forms API: body cap, template checks, case-insensitive names, coalesced
autosave events."""

import copy
import threading

import pytest
from django.db import IntegrityError, connection, transaction

from apps.forms import audit
from apps.forms.engine import default_application_schema
from apps.forms.models import Form, FormTemplate
from apps.jobs.factories import JobPostFactory
from core.models import Event
from core.testing.asserts import assert_event, assert_problem
from core.testing.clients import client_for

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc"


def canonical():
    return default_application_schema("Declaration text.")


@pytest.fixture
def job(company, department):
    return JobPostFactory(company=company, requisition__department=department, state="draft")


def url(job, tail="form/draft"):
    return f"{BASE}/jobs/{job.pk}/{tail}"


def extra_section(schema, n):
    out = copy.deepcopy(schema)
    out["sections"].append(
        {
            "id": f"sextra{n}aa",
            "title": f"Section {n}",
            "items": [
                {
                    "id": f"qextra{n}aa",
                    "type": "short_text",
                    "label": f"Q{n}",
                    "required": False,
                    "pii": "none",
                    "validation": {"maxLength": 500},
                }
            ],
        }
    )
    return out


def test_an_oversized_body_is_refused_before_it_is_read(api, hr_admin, job):
    client = api(hr_admin)
    schema = client.get(url(job)).json()["schema"]
    schema["sections"][0]["title"] = "x" * 1_300_000
    resp = client.put(url(job), {"schema": schema}, format="json")
    assert_problem(resp, 413, "PAYLOAD_TOO_LARGE")
    resp = client.post(f"{BASE}/form-templates", {"name": "Big", "schema": schema}, format="json")
    assert_problem(resp, 413, "PAYLOAD_TOO_LARGE")
    assert Form.objects.get(job_post=job).draft_schema["sections"][0]["title"] == "Your details"


def test_start_from_a_template_runs_the_same_checks_as_a_save(api, hr_admin, job, company):
    broken = extra_section(canonical(), 1)
    broken["sections"][1]["items"][0]["id"] = "q_broken"
    tmpl = FormTemplate.objects.create(
        company=company, name="Old", kind="application", schema=broken
    )
    client = api(hr_admin)
    body = {"templateId": str(tmpl.pk)}
    resp = client.post(url(job, "form/draft/from-template"), body, format="json")
    fields = assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    assert any(path.endswith(".id") for path in fields)
    no_block = FormTemplate.objects.create(
        company=company, name="Hollow", kind="application", schema={**canonical(), "sections": []}
    )
    resp = client.post(
        url(job, "form/draft/from-template"), {"templateId": str(no_block.pk)}, format="json"
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_a_checklist_kind_template_is_not_a_form_template(api, hr_admin, company):
    other = FormTemplate.objects.create(
        company=company, name="Docs", kind="checklist", schema={"kind": "checklist"}
    )
    client = api(hr_admin)
    assert client.get(f"{BASE}/form-templates").json()["results"] == []
    assert_problem(client.get(f"{BASE}/form-templates/{other.pk}"), 404, "NOT_FOUND")


def test_the_database_refuses_template_names_that_differ_only_in_capitals(company):
    FormTemplate.objects.create(company=company, name="Standard", kind="application", schema={})
    with pytest.raises(IntegrityError), transaction.atomic():
        FormTemplate.objects.create(company=company, name="STANDARD", kind="application", schema={})
    FormTemplate.objects.create(company=company, name="Standard", kind="checklist", schema={})


@pytest.mark.django_db(transaction=True)
def test_two_saves_of_the_same_template_name_at_once_leave_one(company, hr_admin):
    schema = canonical()
    results: list[int] = []
    gate = threading.Barrier(2)

    def run(name):
        try:
            client = client_for(hr_admin)
            gate.wait(timeout=10)
            resp = client.post(
                f"{BASE}/form-templates", {"name": name, "schema": schema}, format="json"
            )
            results.append(resp.status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(n,)) for n in ("Standard", "STANDARD")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results) == [201, 409]
    assert FormTemplate.objects.count() == 1


def test_draft_saved_events_are_coalesced_per_person(api, hr_admin, recruiter, job, monkeypatch):
    client = api(hr_admin)
    schema = client.get(url(job)).json()["schema"]
    for i in range(4):
        schema = extra_section(schema, i)
        assert client.put(url(job), {"schema": schema}, format="json").status_code == 200
    assert Event.objects.filter(event_type="forms.form.draft_saved").count() == 1
    # another person's first save is recorded
    schema = extra_section(schema, 7)
    assert api(recruiter).put(url(job), {"schema": schema}, format="json").status_code == 200
    assert Event.objects.filter(event_type="forms.form.draft_saved").count() == 2
    # after the window the same person is recorded again, and publishing always is
    monkeypatch.setattr(audit, "WINDOW_SECONDS", 0)
    schema = extra_section(schema, 8)
    assert client.put(url(job), {"schema": schema}, format="json").status_code == 200
    assert Event.objects.filter(event_type="forms.form.draft_saved").count() == 3
    assert client.post(url(job, "form/publish")).status_code == 201
    assert_event("forms.form.published")
