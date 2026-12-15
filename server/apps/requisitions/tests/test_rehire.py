"""Rehire requisitions (v1.6 item 5a): the API wire shape, filter, export, import and the rule that
the former employee never leaves the internal screens (no public, candidate or job payload)."""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from apps.forms.factories import ensure_form_version
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import RequisitionFactory, member
from apps.requisitions.models import Requisition
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

NAME, CODE = "Asha Verma", "VT-0412"


@pytest.fixture
def hm(make_user, company, department):
    return make_user(company=company, roles=["hiring_manager"], departments=[department])


@pytest.fixture
def base(company):
    return f"/api/v1/c/{company.slug}/requisitions"


def body(department, **over):
    payload = {
        "department": str(department.pk),
        "roleTitle": "Audit Associate",
        "grade": "L2",
        "openings": 1,
        "reason": "rehire",
        "formerEmployeeName": NAME,
        "formerEmployeeId": CODE,
        "justification": "Returning after a career break",
        "budgetMin": 400000,
        "budgetMax": 600000,
        "targetJoining": "2027-02-01",
    }
    payload.update(over)
    return payload


def rehire(company, department, raised_by, **over):
    over.setdefault("state", "approved")
    return RequisitionFactory(
        company=company,
        department=department,
        raised_by=raised_by,
        reason="rehire",
        former_employee_name=NAME,
        former_employee_id=CODE,
        **over,
    )


# --- create / edit / read ---


def test_create_and_read_a_rehire_in_camel_case(api, hm, department, base):
    created = api(hm).post(base, body(department), format="json")
    assert created.status_code == 201, created.content
    data = created.json()
    assert data["reason"] == "rehire"
    assert data["formerEmployeeName"] == NAME and data["formerEmployeeId"] == CODE
    assert data["replacingWhom"] == ""
    got = api(hm).get(f"{base}/{data['id']}").json()
    assert got["formerEmployeeId"] == CODE
    event = Event.objects.get(event_type="requisitions.requisition.created")
    assert event.payload["after"]["former_employee_name"] == NAME  # internal audit trail


def test_a_rehire_without_the_former_employee_is_a_field_error(api, hm, department, base):
    resp = api(hm).post(
        base, body(department, formerEmployeeName="", formerEmployeeId=""), format="json"
    )
    problem = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert {"formerEmployeeName", "formerEmployeeId"} <= set(problem["fieldErrors"])
    assert Requisition.objects.count() == 0


def test_bad_former_employee_values_are_refused(api, hm, department, base):
    for over in (
        {"formerEmployeeId": "x; drop table"},
        {"formerEmployeeName": "<img src=x onerror=alert(1)>"},
        {"formerEmployeeId": "9" * 41},
    ):
        resp = api(hm).post(base, body(department, **over), format="json")
        assert_problem(resp, 400, "VALIDATION_ERROR")


def test_edit_to_rehire_and_the_same_edit_again_changes_nothing(api, hm, department, base):
    draft = api(hm).post(base, body(department, reason="new_role"), format="json").json()
    patch = {"reason": "rehire", "formerEmployeeName": NAME, "formerEmployeeId": CODE}
    first = api(hm).patch(f"{base}/{draft['id']}", patch, format="json")
    assert first.status_code == 200 and first.json()["formerEmployeeId"] == CODE
    second = api(hm).patch(f"{base}/{draft['id']}", patch, format="json")  # runs twice
    assert second.status_code == 200
    assert_event("requisitions.requisition.updated", count=1)


def test_mass_assignment_cannot_set_state_or_owner(api, hm, department, base):
    resp = api(hm).post(base, body(department, state="approved", raisedBy="x"), format="json")
    assert resp.status_code == 201 and resp.json()["state"] == "draft"


def test_former_employee_data_follows_the_same_row_scoping(
    api, hm, make_user, company, department, base
):
    from apps.masters.models import Department

    tax = Department.objects.create(company=company, name="Tax", code="TAX")
    other_hm = make_user(company=company, roles=["hiring_manager"], departments=[tax])
    hidden = rehire(company, tax, other_hm, state="submitted", decided_by=None, decided_at=None)
    assert_problem(api(hm).get(f"{base}/{hidden.pk}"), 404, "NOT_FOUND")
    assert CODE not in api(hm).get(base).content.decode()
    assert CODE not in api(hm).get(f"{base}/export?format=csv").content.decode("utf-8-sig")


def test_other_company_cannot_read_a_rehire(api, outsider, company, department, hm, base):
    req = rehire(company, department, hm)
    assert_other_company_denied(api(outsider), "get", f"{base}/{req.pk}")
    assert_other_company_denied(api(outsider), "get", base)


def test_rehire_permission_matrix(
    api, hr_admin, hm, recruiter, panel_user, outsider, department, company, base
):
    req = rehire(company, department, hm)
    assert_permission_matrix(
        f"{base}/{req.pk}", "get", allowed=[hr_admin, hm, recruiter], denied=[panel_user, outsider]
    )
    assert_permission_matrix(
        base, "post", allowed=[hr_admin, hm], denied=[recruiter, panel_user, outsider],
        data_factory=lambda user: body(department),
    )  # fmt: skip


# --- filter, export, history ---


def test_filter_by_rehire(api, hr_admin, company, department, hm, base):
    r = rehire(company, department, hm)
    RequisitionFactory(company=company, department=department, raised_by=hm, reason="new_role")
    got = api(hr_admin).get(f"{base}?reason=rehire").json()["results"]
    assert [row["id"] for row in got] == [str(r.pk)]
    assert_problem(api(hr_admin).get(f"{base}?reason=boomerang"), 400, "VALIDATION_ERROR")


def test_export_has_the_former_employee_columns(api, hr_admin, company, department, hm, base):
    rehire(company, department, hm, number="REQ-VDTC-2026-0009")
    resp = api(hr_admin).get(f"{base}/export?format=xlsx")
    sheet = load_workbook(io.BytesIO(resp.content)).active
    header = [c.value for c in sheet[1]]
    row = {h: c.value for h, c in zip(header, sheet[2], strict=True)}
    assert row["Reason"] == "Rehire"
    assert row["Former employee"] == NAME and row["Former employee ID"] == CODE


def test_history_shows_the_former_employee_to_internal_viewers_only(
    api, hr_admin, hm, panel_user, company, department, base
):
    created = api(hm).post(base, body(department), format="json").json()
    text = api(hr_admin).get(f"{base}/{created['id']}/history").content.decode()
    assert CODE in text
    assert api(panel_user).get(f"{base}/{created['id']}/history").status_code == 403


# --- import ---

IMPORT = "/api/v1/c/vdtc/imports/requisitions"


def _import(client, rows):
    resp = client.post(f"{IMPORT}/validate", {"filename": "r.xlsx", "rows": rows}, format="json")
    assert resp.status_code == 200, resp.content
    batch = resp.json()
    ok = [r["index"] for r in batch["rows"] if r["status"] != "invalid"]
    done = client.post(
        f"{IMPORT}/commit", {"batchId": batch["batchId"], "rowIndexes": ok}, format="json"
    )
    assert done.status_code == 200, done.content
    return batch, done.json()


def import_row(**over):
    row = {
        "departmentCode": "AUD",
        "roleTitle": "Audit Associate",
        "reason": "Rehire",
        "openings": "1",
        "justification": "Returning",
        "formerEmployeeName": NAME,
        "formerEmployeeId": CODE,
        "targetJoining": "01-02-2027",
    }
    row.update(over)
    return row


def test_import_creates_a_rehire_draft_and_the_same_file_twice_adds_nothing(api, hm):
    first_batch, first = _import(api(hm), [import_row()])
    assert first["created"] == 1
    made = Requisition.objects.get()
    assert made.reason == "rehire" and made.state == "draft"
    assert (made.former_employee_name, made.former_employee_id) == (NAME, CODE)
    _, second = _import(api(hm), [import_row()])  # runs twice
    assert second["created"] == 0 and Requisition.objects.count() == 1


def test_import_rejects_a_rehire_row_without_the_former_employee(api, hm):
    _, result = _import(api(hm), [import_row(formerEmployeeName="", formerEmployeeId="")])
    assert result["created"] == 0 and result["failed"] == 1
    assert {"formerEmployeeName", "formerEmployeeId"} <= set(result["rows"][0]["errors"])
    assert Requisition.objects.count() == 0


def test_import_schema_lists_the_new_columns_and_reason(api, hm):
    schema = api(hm).get(f"{IMPORT}/schema").json()
    keys = [c["key"] for c in schema["columns"]]
    assert "formerEmployeeName" in keys and "formerEmployeeId" in keys
    reason = next(c for c in schema["columns"] if c["key"] == "reason")
    assert "Rehire" in reason["choices"]


# --- the former employee never leaves ---


def _assert_clean(text: str) -> None:
    assert NAME not in text and CODE not in text
    assert "formerEmployee" not in text and "former_employee" not in text


def test_job_detail_shows_the_reason_but_never_the_former_employee(
    api, hr_admin, company, department, hm
):
    req = rehire(company, department, hm)
    job = JobPostFactory(company=company, requisition=req, state="draft")
    resp = api(hr_admin).get(f"/api/v1/c/vdtc/jobs/{job.pk}")
    assert resp.status_code == 200
    assert resp.json()["requisition"]["reason"] == "rehire"
    _assert_clean(resp.content.decode())
    listing = api(hr_admin).get("/api/v1/c/vdtc/jobs")
    _assert_clean(listing.content.decode())
    eligible = api(hr_admin).get("/api/v1/c/vdtc/jobs/eligible-requisitions")
    _assert_clean(eligible.content.decode())


def test_panel_only_user_gets_no_requisition_at_all(api, company, department, hm):
    from apps.masters.models import Department

    other = Department.objects.create(company=company, name="Tax", code="TAX")
    panelist = member(company, ["hiring_manager"], departments=[other])
    job = JobPostFactory(
        company=company,
        requisition=rehire(company, department, hm),
        state="draft",
        panel=[panelist],
    )
    got = api(panelist).get(f"/api/v1/c/vdtc/jobs/{job.pk}")
    assert got.status_code == 200 and got.json()["requisition"] is None
    _assert_clean(got.content.decode())


def test_public_careers_payloads_never_carry_the_former_employee(anon_api, company, department, hm):
    req = rehire(company, department, hm)
    job = JobPostFactory(
        company=company,
        requisition=req,
        state="published",
        title="Audit Associate",
        slug="audit-associate",
    )
    ensure_form_version(job)
    base = f"/api/v1/public/companies/{company.slug}"
    for url in (base, f"{base}/jobs", f"{base}/jobs/{job.slug}"):
        resp = anon_api.get(url)
        assert resp.status_code == 200, resp.content
        text = resp.content.decode()
        _assert_clean(text)
        assert "rehire" not in text.lower()


# --- import: IDs keep their zeros; ignored columns are flagged ---


def _xlsx(rows):
    from openpyxl import Workbook

    wb = Workbook()
    sheet = wb.active
    for r in rows:
        sheet.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


HEADERS = ["Department code", "Role title", "Reason", "Openings", "Former employee name",
           "Former employee ID"]  # fmt: skip


def test_the_template_formats_the_id_column_as_text(api, hm):
    resp = api(hm).get(f"{IMPORT}/template")
    sheet = load_workbook(io.BytesIO(resp.content))["Import"]
    headers = [c.value for c in sheet[1]]
    letter = chr(ord("A") + headers.index("Former employee ID"))
    assert sheet.column_dimensions[letter].number_format == "@"
    assert sheet[f"{letter}2"].number_format == "@"


def test_a_number_in_the_id_column_is_refused_with_the_fix(api, hm):
    from django.core.files.uploadedfile import SimpleUploadedFile

    data = _xlsx([HEADERS, ["AUD", "Auditor", "Rehire", 1, "Asha Verma", 412]])  # 0412 lost its 0
    resp = api(hm).post(
        f"{IMPORT}/parse", {"file": SimpleUploadedFile("r.xlsx", data)}, format="multipart"
    )
    problem = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "Format the Former employee ID column as text" in problem["detail"]
    assert "Row 2" in problem["detail"]


def test_a_text_id_keeps_its_zero_through_the_upload(api, hm):
    from django.core.files.uploadedfile import SimpleUploadedFile

    data = _xlsx([HEADERS, ["AUD", "Auditor", "Rehire", 1, "Asha Verma", "0412"]])
    resp = api(hm).post(
        f"{IMPORT}/parse", {"file": SimpleUploadedFile("r.xlsx", data)}, format="multipart"
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["rows"][0]["Former employee ID"] == "0412"


def test_an_id_that_looks_like_a_lost_zero_is_a_row_error(api, hm):
    resp = api(hm).post(
        f"{IMPORT}/validate",
        {"filename": "r.csv", "rows": [import_row(formerEmployeeId="412.0")]},
        format="json",
    )
    errors = resp.json()["rows"][0]["errors"]
    assert errors["formerEmployeeId"] == ["Format the Former employee ID column as text."]


def test_former_employee_columns_on_a_non_rehire_row_are_flagged_as_ignored(api, hm):
    resp = api(hm).post(
        f"{IMPORT}/validate",
        {"filename": "r.xlsx", "rows": [import_row(reason="New role")]},
        format="json",
    )
    row = resp.json()["rows"][0]
    assert row["status"] == "valid"
    assert set(row["warnings"]) == {"formerEmployeeName", "formerEmployeeId"}
    done = api(hm).post(
        f"{IMPORT}/commit",
        {"batchId": resp.json()["batchId"], "rowIndexes": [0]},
        format="json",
    )
    assert done.json()["created"] == 1
    assert Requisition.objects.get().former_employee_id == ""
    clean = api(hm).post(
        f"{IMPORT}/validate", {"filename": "r2.xlsx", "rows": [import_row()]}, format="json"
    )
    assert "warnings" not in clean.json()["rows"][0]


def test_the_schema_marks_the_id_column_as_text_only(api, hm):
    schema = api(hm).get(f"{IMPORT}/schema").json()
    by_key = {c["key"]: c for c in schema["columns"]}
    assert by_key["formerEmployeeId"]["asText"] is True
    assert "asText" not in by_key["formerEmployeeName"]
