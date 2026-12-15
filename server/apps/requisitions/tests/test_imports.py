"""Excel import of requisitions (U11 C4): drafts only, same file twice creates nothing, invalid rows
are reported per row, only people who may create can import."""

from __future__ import annotations

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook

from apps.masters.models import Department
from apps.notifications.models import Notification
from apps.requisitions.models import Requisition
from core.models import Event
from core.testing.asserts import assert_other_company_denied, assert_permission_matrix

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc/imports/requisitions"


@pytest.fixture
def importer(make_user, company, department):
    return make_user(company=company, roles=["hiring_manager"], departments=[department])


def row(**over):
    base = {
        "departmentCode": "AUD",
        "roleTitle": "Audit Associate",
        "reason": "New role",
        "openings": "2",
        "grade": "L2",
        "justification": "New engagement",
        "budgetMin": "400000",
        "budgetMax": "600000",
        "targetJoining": "01-02-2027",
    }
    base.update(over)
    return base


def run_import(client, rows, filename="requisitions.xlsx"):
    resp = client.post(f"{BASE}/validate", {"filename": filename, "rows": rows}, format="json")
    assert resp.status_code == 200, resp.content
    batch = resp.json()
    indexes = [r["index"] for r in batch["rows"] if r["status"] != "invalid"]
    done = client.post(
        f"{BASE}/commit", {"batchId": batch["batchId"], "rowIndexes": indexes}, format="json"
    )
    assert done.status_code == 200, done.content
    return batch, done.json()


def test_import_creates_unnumbered_drafts_raised_by_the_importer(api, importer, department):
    rows = [row(), row(roleTitle="Senior Auditor", targetJoining="01-03-2027")]
    batch, result = run_import(api(importer), rows)
    assert result["created"] == 2 and result["failed"] == 0
    made = list(Requisition.objects.order_by("created_at"))
    assert [r.state for r in made] == ["draft", "draft"]
    assert all(r.number is None and r.raised_by == importer for r in made)
    first = made[0]
    assert (first.department, first.openings, first.reason) == (department, 2, "new_role")
    assert (first.budget_min, first.budget_max) == (400000, 600000)
    assert first.target_joining.isoformat() == "2027-02-01"
    events = Event.objects.filter(event_type="requisitions.requisition.created", source="import")
    assert events.count() == 2
    assert all(e.payload["import_batch_id"] == batch["batchId"] for e in events)


def test_import_does_not_notify_or_number_anything(api, importer, hr_admin):
    run_import(api(importer), [row()])
    assert Notification.objects.count() == 0
    assert Requisition.objects.get().number is None


def test_the_same_file_twice_creates_nothing_new(api, importer):
    client = api(importer)
    rows = [row(), row(roleTitle="Senior Auditor")]
    _, first = run_import(client, rows)
    assert first["created"] == 2
    events = Event.objects.filter(event_type="requisitions.requisition.created").count()
    _, second = run_import(client, rows)
    assert second["created"] == 0 and second["failed"] == 0
    # the same rows plus one more are a new batch: the old rows are skipped, only the new one is made
    extra = row(roleTitle="Manager")
    _, third = run_import(client, [*rows, extra], filename="copy.xlsx")
    assert third["created"] == 1 and third["skippedDuplicate"] == 2
    assert Requisition.objects.count() == 3
    assert Event.objects.filter(event_type="requisitions.requisition.created").count() == events + 1


def test_committing_one_batch_twice_runs_twice(api, importer):
    client = api(importer)
    batch = client.post(
        f"{BASE}/validate", {"filename": "r.xlsx", "rows": [row()]}, format="json"
    ).json()
    payload = {"batchId": batch["batchId"], "rowIndexes": [0]}
    first = client.post(f"{BASE}/commit", payload, format="json").json()
    second = client.post(f"{BASE}/commit", payload, format="json").json()
    assert first["created"] == 1 and second["created"] == 0
    assert Requisition.objects.count() == 1


def test_duplicates_are_found_by_department_title_and_joining_date(
    api, importer, company, department
):
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    run_import(api(importer), [row()])
    rows = [
        row(roleTitle="  audit   ASSOCIATE "),  # same key, spaces and case ignored: duplicate
        row(targetJoining="01-03-2027"),  # other date: new
        row(departmentCode="TAX"),  # other department: new
        row(),  # the first again within the file: duplicate
    ]
    batch, result = run_import(api(importer), rows, "second.xlsx")
    assert [r["status"] for r in batch["rows"]] == ["duplicate", "valid", "valid", "duplicate"]
    assert result["created"] == 2 and other.requisitions.count() == 1


def test_a_requisition_in_any_state_blocks_the_row(api, importer, hr_admin, company, department):
    Requisition.objects.create(
        company=company, department=department, role_title="Audit Associate", openings=1,
        state="submitted", number="REQ-VDTC-2026-0001", raised_by=hr_admin,
        target_joining="2027-02-01",
    )  # fmt: skip
    batch, result = run_import(api(importer), [row()])
    assert batch["rows"][0]["status"] == "duplicate" and result["created"] == 0


def test_invalid_rows_are_reported_per_row(api, importer, other_company, company):
    Department.objects.create(company=other_company, name="Tax", code="XTX")
    Department.objects.create(company=company, name="Old", code="OLD", status="inactive")
    rows = [
        row(),
        row(departmentCode="NOPE"),  # unknown
        row(departmentCode="XTX"),  # another company's department
        row(departmentCode="OLD"),  # inactive
        row(roleTitle=""),
        row(openings="abc"),
        row(targetJoining="2027-02-01"),  # not DD-MM-YYYY
        row(reason="Maybe"),
    ]
    batch, result = run_import(api(importer), rows)
    statuses = [r["status"] for r in batch["rows"]]
    assert statuses == ["valid"] + ["invalid"] * 7
    assert "departmentCode" in batch["rows"][1]["errors"]
    assert "departmentCode" in batch["rows"][2]["errors"]
    assert "departmentCode" in batch["rows"][3]["errors"]
    assert "roleTitle" in batch["rows"][4]["errors"]
    assert "openings" in batch["rows"][5]["errors"]
    assert "targetJoining" in batch["rows"][6]["errors"]
    assert "reason" in batch["rows"][7]["errors"]
    assert result["created"] == 1 and Requisition.objects.count() == 1


def test_business_rules_failures_land_on_the_import_columns(api, importer):
    rows = [
        row(reason="Replacement", grade="", justification=""),
        row(roleTitle="Budget", budgetMin="900000", budgetMax="100000"),
        row(roleTitle="Zero", openings="0"),
    ]
    batch, result = run_import(api(importer), rows)
    by_index = {r["index"]: r for r in result["rows"]}
    assert result["created"] == 0 and result["failed"] == 3
    assert {"replacingWhom", "grade", "justification"} <= set(by_index[0]["errors"])
    assert "budgetMax" in by_index[1]["errors"]
    assert "openings" in by_index[2]["errors"]
    assert Requisition.objects.count() == 0


def test_a_replacement_row_with_everything_is_created(api, importer):
    rows = [row(reason="replacement", replacingWhom="A. Sharma")]
    _, result = run_import(api(importer), rows)
    assert result["created"] == 1
    made = Requisition.objects.get()
    assert made.reason == "replacement" and made.replacing_whom == "A. Sharma"


def test_blank_reason_means_new_role_and_budget_and_date_may_be_blank(api, importer):
    _, result = run_import(
        api(importer), [row(reason="", budgetMin="", budgetMax="", targetJoining="")]
    )
    assert result["created"] == 1
    made = Requisition.objects.get()
    assert made.reason == "new_role" and made.budget_min is None and made.target_joining is None


def test_openings_is_required(api, importer):
    resp = api(importer).post(
        f"{BASE}/validate", {"filename": "r.xlsx", "rows": [row(openings="")]}, format="json"
    )
    assert resp.json()["rows"][0]["status"] == "invalid"
    assert Requisition.objects.count() == 0


def test_import_permission_matrix(api, hr_admin, importer, recruiter, panel_user, outsider):
    for suffix, method in (("schema", "get"), ("template", "get")):
        assert_permission_matrix(
            f"{BASE}/{suffix}", method,
            allowed=[hr_admin, importer], denied=[recruiter, panel_user, outsider],
        )  # fmt: skip
    assert_permission_matrix(
        f"{BASE}/validate", "post", allowed=[hr_admin, importer],
        denied=[recruiter, panel_user, outsider],
        data_factory=lambda u: {"filename": "x.xlsx", "rows": [row()]},
    )  # fmt: skip
    assert_other_company_denied(api(outsider), "get", f"{BASE}/schema")


def test_the_template_has_headers_an_example_and_department_codes(api, importer, department):
    resp = api(importer).get(f"{BASE}/template")
    assert resp.status_code == 200
    book = load_workbook(io.BytesIO(resp.content))
    sheet = book["Import"]
    headers = [c.value for c in sheet[1]]
    assert headers[:3] == ["Department code", "Role title", "Reason"]
    assert [c.value for c in sheet[2]][0] == "AUD"
    assert "Target joining date" in headers
    lists = book["Lists"]
    assert lists.cell(row=1, column=1).value == "AUD"


def test_parse_reads_an_uploaded_file(api, importer):
    book = Workbook()
    sheet = book.active
    headers = [c["header"] for c in api(importer).get(f"{BASE}/schema").json()["columns"]]
    sheet.append(headers)
    sheet.append(
        ["AUD", "Senior Auditor", "New role", 3, "L3", "", "", "", "New engagement", 500000,
         700000, "01-02-2027"]
    )  # fmt: skip
    buffer = io.BytesIO()
    book.save(buffer)
    resp = api(importer).post(
        f"{BASE}/parse",
        {"file": SimpleUploadedFile("r.xlsx", buffer.getvalue())},
        format="multipart",
    )
    assert resp.status_code == 200, resp.content
    parsed = resp.json()
    assert parsed["rows"][0]["Role title"] == "Senior Auditor"
    assert parsed["rows"][0]["Openings"] == 3
