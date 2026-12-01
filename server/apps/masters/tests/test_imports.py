import io

import pytest
from openpyxl import Workbook, load_workbook

from apps.masters.models import Department, EmploymentType, Location, RejectionReason
from core.models import Event
from core.testing.asserts import assert_other_company_denied, assert_permission_matrix

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc/imports"


def run_import(client, entity, rows, filename="masters.xlsx"):
    """validate then commit every row that is not invalid (what the import dialog does)."""
    resp = client.post(
        f"{BASE}/{entity}/validate", {"filename": filename, "rows": rows}, format="json"
    )
    assert resp.status_code == 200, resp.content
    batch = resp.json()
    indexes = [r["index"] for r in batch["rows"] if r["status"] != "invalid"]
    done = client.post(
        f"{BASE}/{entity}/commit",
        {"batchId": batch["batchId"], "rowIndexes": indexes},
        format="json",
    )
    assert done.status_code == 200, done.content
    return batch, done.json()


def test_import_departments_and_duplicates(api, hr_admin, company):
    Department.objects.create(company=company, name="Existing", code="EXI")
    rows = [
        {"name": "Audit", "code": "aud"},
        {"name": "Tax", "code": "TAX"},
        {"name": "Audit again", "code": "AUD"},  # same code inside the file
        {"name": "Existing renamed", "code": "EXI"},  # already in the database
    ]
    batch, result = run_import(api(hr_admin), "departments", rows)
    assert [r["status"] for r in batch["rows"]] == ["valid", "valid", "duplicate", "duplicate"]
    assert result["created"] == 2 and result["skippedDuplicate"] == 2 and result["failed"] == 0
    assert set(Department.objects.values_list("code", flat=True)) == {"AUD", "TAX", "EXI"}
    assert Department.objects.get(code="EXI").name == "Existing"  # never updated
    created = Event.objects.filter(event_type="masters.department.created", source="import")
    assert created.count() == 2
    assert all(e.payload["import_batch_id"] == batch["batchId"] for e in created)


def test_same_file_twice_creates_nothing_new(api, hr_admin, company):
    client = api(hr_admin)
    rows = [{"name": "New Delhi", "code": "DEL"}, {"name": "Mumbai", "code": ""}]
    _, first = run_import(client, "locations", rows)
    assert first["created"] == 2
    events = Event.objects.count()
    _, second = run_import(client, "locations", rows)
    assert second["created"] == 0 and second["failed"] == 0
    assert Location.objects.count() == 2
    assert Event.objects.filter(event_type="masters.location.created").count() == 2
    # a file with the same rows but a different file name is a new batch: every row is a skip
    _, third = run_import(client, "locations", rows + [{"name": "Pune", "code": ""}], "other.xlsx")
    assert third["created"] == 1 and third["skippedDuplicate"] == 2
    assert Location.objects.count() == 3
    assert events < Event.objects.count()


def test_commit_twice_runs_twice(api, hr_admin, company):
    client = api(hr_admin)
    batch = client.post(
        f"{BASE}/employment-types/validate",
        {"filename": "t.xlsx", "rows": [{"name": "Apprentice"}]},
        format="json",
    ).json()
    payload = {"batchId": batch["batchId"], "rowIndexes": [0]}
    first = client.post(f"{BASE}/employment-types/commit", payload, format="json").json()
    second = client.post(f"{BASE}/employment-types/commit", payload, format="json").json()
    assert first["created"] == 1 and second["created"] == 0
    assert EmploymentType.objects.filter(name="Apprentice").count() == 1


def test_invalid_code_is_reported_per_row(api, hr_admin, company):
    rows = [
        {"name": "Good", "code": "GOOD"},
        {"name": "Bad hyphen", "code": "A-B"},
        {"name": "Bad start", "code": "9XY"},
        {"name": "", "code": "NONAME"},
        {"name": "No code", "code": ""},
    ]
    batch, result = run_import(api(hr_admin), "departments", rows)
    statuses = [r["status"] for r in batch["rows"]]
    assert statuses == ["valid", "valid", "valid", "invalid", "invalid"]
    assert "name" in batch["rows"][3]["errors"] and "code" in batch["rows"][4]["errors"]
    by_index = {r["index"]: r for r in result["rows"]}
    assert result["created"] == 1 and result["failed"] == 2
    assert by_index[1]["status"] == "failed" and "code" in by_index[1]["errors"]
    assert by_index[2]["status"] == "failed" and "code" in by_index[2]["errors"]
    assert list(Department.objects.values_list("code", flat=True)) == ["GOOD"]


def test_location_code_clash_with_another_name_is_an_error_not_a_skip(api, hr_admin, company):
    Location.objects.create(company=company, name="Delhi", code="DEL")
    _, result = run_import(api(hr_admin), "locations", [{"name": "Noida", "code": "DEL"}])
    assert result["failed"] == 1 and result["skippedDuplicate"] == 0
    assert "code" in result["rows"][0]["errors"]


def test_rejection_reasons_import_ignores_case(api, hr_admin, company):
    RejectionReason.objects.create(company=company, label="Not a fit")
    batch, result = run_import(
        api(hr_admin), "rejection-reasons", [{"label": "NOT A FIT"}, {"label": "Salary too high"}]
    )
    assert [r["status"] for r in batch["rows"]] == ["duplicate", "valid"]
    assert result["created"] == 1 and RejectionReason.objects.count() == 2


def test_other_company_rows_do_not_count_as_duplicates(api, hr_admin, other_company, company):
    Department.objects.create(company=other_company, name="Audit", code="AUD")
    _, result = run_import(api(hr_admin), "departments", [{"name": "Audit", "code": "AUD"}])
    assert result["created"] == 1
    assert Department.objects.filter(company=company, code="AUD").count() == 1


def test_template_and_file_round_trip_twice(api, hr_admin, company):
    client = api(hr_admin)
    template = client.get(f"{BASE}/departments/template")
    assert template.status_code == 200
    headers = [c.value for c in load_workbook(io.BytesIO(template.content))["Import"][1]]
    assert headers == ["Name", "Code"]
    book = Workbook()
    sheet = book.active
    sheet.append(headers)
    sheet.append(["Taxation", "TAX"])
    sheet.append(["Advisory", "ADV"])
    buffer = io.BytesIO()
    book.save(buffer)
    data = buffer.getvalue()
    created = []
    for _ in range(2):
        upload = io.BytesIO(data)
        upload.name = "departments.xlsx"
        parsed = client.post(
            f"{BASE}/departments/parse", {"file": upload}, format="multipart"
        ).json()
        rows = [{"name": r["Name"], "code": r["Code"]} for r in parsed["rows"]]
        _, result = run_import(client, "departments", rows, "departments.xlsx")
        created.append(result["created"])
    assert created == [2, 0]
    assert Department.objects.count() == 2


def test_import_permissions(api, hr_admin, recruiter, hiring_manager, panel_user, outsider):
    for entity in ("departments", "locations", "employment-types", "rejection-reasons"):
        url = f"{BASE}/{entity}/schema"
        assert_permission_matrix(
            url, "get", allowed=[hr_admin], denied=[recruiter, hiring_manager, panel_user, outsider]
        )
        assert_other_company_denied(api(outsider), "get", url)
        assert_other_company_denied(
            api(outsider), "post", f"{BASE}/{entity}/validate", {"filename": "x", "rows": [{}]}
        )
