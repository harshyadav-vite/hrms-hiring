"""Review round C5 for the checklist API: body cap, first-save races, case-insensitive template names."""

import threading

import pytest
from django.db import connection

from apps.documents.models import ChecklistTemplate, DocumentChecklist
from apps.jobs.factories import JobPostFactory
from core.testing.asserts import assert_problem
from core.testing.clients import client_for

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc"


@pytest.fixture
def job(company, department):
    return JobPostFactory(company=company, requisition__department=department, state="draft")


def url(job):
    return f"{BASE}/jobs/{job.pk}/document-checklist"


def item(qid="qaadhaar1", label="Aadhaar"):
    return {
        "id": qid,
        "type": "file",
        "label": label,
        "required": True,
        "pii": "pii",
        "validation": {"accept": ["pdf", "jpg"], "maxSizeMb": 5, "maxFiles": 1},
    }


def schema_with(*items):
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [{"id": "sidentity1", "title": "Identity", "items": list(items)}],
    }


def test_an_oversized_checklist_body_is_refused(api, hr_admin, job):
    big = item(label="x" * 1_300_000)
    resp = api(hr_admin).put(url(job), {"schema": schema_with(big)}, format="json")
    assert_problem(resp, 413, "PAYLOAD_TOO_LARGE")
    assert DocumentChecklist.objects.count() == 0


def test_a_first_save_that_expects_no_checklist_is_stale_when_one_exists(api, hr_admin, job):
    client = api(hr_admin)
    body = {"schema": schema_with(item()), "expectedUpdatedAt": None}
    assert client.put(url(job), body, format="json").status_code == 200
    second = {"schema": schema_with(item("qpan00001", "PAN")), "expectedUpdatedAt": None}
    assert_problem(client.put(url(job), second, format="json"), 409, "STALE_WRITE")
    assert DocumentChecklist.objects.filter(job_post=job).count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_first_saves_at_once_leave_one_winner(company, department, hr_admin):
    job = JobPostFactory(company=company, requisition__department=department, state="draft")
    results: list[int] = []
    gate = threading.Barrier(2)

    def run(label):
        try:
            client = client_for(hr_admin)
            gate.wait(timeout=10)
            body = {"schema": schema_with(item(label=label)), "expectedUpdatedAt": None}
            results.append(client.put(url(job), body, format="json").status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(n,)) for n in ("Aadhaar", "Passport")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results) == [200, 409]
    assert DocumentChecklist.objects.filter(job_post=job).count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_template_saves_with_names_in_different_case_leave_one(company, hr_admin):
    results: list[int] = []
    gate = threading.Barrier(2)

    def run(name):
        try:
            client = client_for(hr_admin)
            gate.wait(timeout=10)
            body = {"name": name, "schema": schema_with(item())}
            results.append(
                client.post(f"{BASE}/checklist-templates", body, format="json").status_code
            )
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(n,)) for n in ("Kit", "KIT")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results) == [201, 409]
    assert ChecklistTemplate.objects.count() == 1
