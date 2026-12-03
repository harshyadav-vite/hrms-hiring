import datetime as dt
import hashlib
import io

import pytest
from openpyxl import Workbook, load_workbook

from core import importer
from core.errors import ValidationFailed
from core.importer import DuplicateRow, ImportColumn, ImportSpec
from core.models import Event, ImportBatch
from core.testing.asserts import assert_event, assert_other_company_denied, assert_problem
from core.tests.models import Secret, Widget

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/imports/widgets"
GLOBAL = "/api/v1/imports/things"


def widget_spec(**overrides):
    def commit_row(row, ctx, batch):
        assert ctx.source == "import" and batch.entity == "widgets"
        return Widget.objects.create(
            company=ctx.company,
            name=row["name"],
            category=row["category"] or "",
            qty=row["qty"],
            born_on=row["bornOn"],
            is_flagged=bool(row["flagged"]),
            created_by=ctx.user,
        )

    def exists(key, ctx):
        return Widget.objects.filter(company=ctx.company, name__iexact=key[0]).exists()

    spec = dict(
        entity="widgets",
        scope="company",
        permission="masters.manage",
        columns=[
            ImportColumn("name", "Name", "text", required=True, example="Bolt"),
            ImportColumn("category", "Category", "enum", choices=["x", "y"], example="x"),
            ImportColumn("qty", "Quantity", "number", example="5"),
            ImportColumn("bornOn", "Born on", "date", example="30-11-2026"),
            ImportColumn("flagged", "Flagged", "boolean", example="No"),
        ],
        natural_key=lambda row, ctx: (row["name"].lower(),),
        commit_row=commit_row,
        exists=exists,
    )
    spec.update(overrides)
    return ImportSpec(**spec)


@pytest.fixture
def spec(monkeypatch):
    s = widget_spec()
    monkeypatch.setattr(importer, "all_specs", lambda: [s])
    return s


def rows(*names):
    return [
        {"name": n, "category": "x", "qty": "3", "bornOn": "01-02-2026", "flagged": "yes"}
        for n in names
    ]


def checksum(text="file"):
    return hashlib.sha256(text.encode()).hexdigest()


def validate(client, data, text="file"):
    return client.post(
        f"{BASE}/validate",
        {"filename": "w.xlsx", "checksum": checksum(text), "rows": data},
        format="json",
    )


# --- spec rules ---------------------------------------------------------------------------------------


def test_spec_rejects_snake_case_keys_and_unknown_types():
    with pytest.raises(ValueError):
        ImportSpec(
            "x",
            "company",
            "masters.manage",
            [ImportColumn("full_name", "Name")],
            lambda r, c: (),
            lambda r, c, b: None,
        )
    with pytest.raises(ValueError):
        ImportSpec(
            "x",
            "company",
            "masters.manage",
            [ImportColumn("name", "Name", "color")],
            lambda r, c: (),
            lambda r, c, b: None,
        )


# --- schema / template --------------------------------------------------------------------------------


def test_schema_shape(api, hr_admin, spec):
    body = api(hr_admin).get(f"{BASE}/schema").json()
    assert body["entity"] == "widgets" and body["maxRows"] == 5000
    by_key = {c["key"]: c for c in body["columns"]}
    assert by_key["name"] == {
        "key": "name", "header": "Name", "type": "text", "required": True, "help": "", "example": "Bolt",
    }  # fmt: skip
    assert by_key["category"]["choices"] == ["x", "y"] and by_key["flagged"]["choices"] == [
        "Yes",
        "No",
    ]
    assert "choices" not in by_key["qty"]


def test_template_columns_equal_the_schema(api, hr_admin, spec):
    client = api(hr_admin)
    schema = client.get(f"{BASE}/schema").json()
    resp = client.get(f"{BASE}/template")
    assert resp.status_code == 200 and "spreadsheetml" in resp["Content-Type"]
    book = load_workbook(io.BytesIO(resp.content))
    sheet = book["Import"]
    assert [c.value for c in sheet[1]] == [c["header"] for c in schema["columns"]]
    assert [str(c.value) for c in sheet[2]] == [c["example"] for c in schema["columns"]]
    assert sheet["A2"].comment is not None  # the example row is marked
    assert sheet["A2"].font.italic
    assert len(sheet.data_validations.dataValidation) == 2  # category and flagged drop-downs
    info = [[c.value for c in row] for row in book["Columns"].iter_rows(min_row=2)]
    assert [row[0] for row in info] == [c["key"] for c in schema["columns"]]
    assert book["Lists"].sheet_state == "hidden"


# --- parse ----------------------------------------------------------------------------------------------


def xlsx(table):
    wb = Workbook()
    for row in table:
        wb.active.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _post_file(client, name, data, path):
    file = io.BytesIO(data)
    file.name = name
    return client.post(f"{BASE}/{path}", {"file": file}, format="multipart")


def test_parse_xlsx_returns_headers_and_rows_with_dd_mm_yyyy_dates(api, hr_admin, spec):
    data = xlsx(
        [
            ["Name", "Born on", "Quantity"],
            ["Bolt", dt.datetime(2026, 11, 30), 5.0],
            ["", None, None],
            ["Nut", "01-02-2026", 7],
        ]
    )
    body = _post_file(api(hr_admin), "w.xlsx", data, "parse").json()
    assert body["headers"] == ["Name", "Born on", "Quantity"]
    assert body["rows"] == [
        {"Name": "Bolt", "Born on": "30-11-2026", "Quantity": 5},
        {"Name": "Nut", "Born on": "01-02-2026", "Quantity": 7},
    ]  # the blank row is dropped


def test_parse_ignores_the_untouched_example_row(api, hr_admin, spec):
    data = xlsx(
        [
            ["Name", "Category", "Quantity", "Born on", "Flagged"],
            ["Bolt", "x", "5", "30-11-2026", "No"],
            ["Real", "y", "1", "01-01-2026", "Yes"],
        ]
    )
    assert [
        r["Name"] for r in _post_file(api(hr_admin), "w.xlsx", data, "parse").json()["rows"]
    ] == ["Real"]


def test_parse_csv_with_bom_and_commas(api, hr_admin, spec):
    data = '﻿Name,Quantity\r\n"Bolt, large",5\r\n'.encode()
    body = _post_file(api(hr_admin), "w.csv", data, "parse").json()
    assert body["rows"] == [{"Name": "Bolt, large", "Quantity": "5"}]


def test_formulas_are_read_as_plain_text_not_evaluated(api, hr_admin, spec):
    data = xlsx([["Name", "Quantity"], ['=HYPERLINK("http://evil","x")', "=1+1"]])
    row = _post_file(api(hr_admin), "w.xlsx", data, "parse").json()["rows"][0]
    assert (
        row["Name"] == '=HYPERLINK("http://evil","x")' and row["Quantity"] == "=1+1"
    )  # text, never run
    result = importer.validate_rows(spec, [{"name": row["Name"], "qty": row["Quantity"]}], None)[0]
    assert (
        result["status"] == "invalid" and "qty" in result["errors"]
    )  # the user sees it, nothing computes


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("w.xlsx", b"MZ not a workbook", "FILE_CONTENT_MISMATCH"),
        ("w.xlsx", b"", "FILE_EMPTY"),
        ("w.pdf", b"%PDF-1.4", "FILE_TYPE_NOT_ALLOWED"),
        ("w.csv", b"a,b\x00c", "FILE_CONTENT_MISMATCH"),
        ("w.xlsx", b"PK\x03\x04" + b"0" * 6 * 1024 * 1024, "FILE_TOO_LARGE"),
    ],
)
def test_parse_refuses_bad_files(api, hr_admin, spec, name, data, code):
    assert_problem(_post_file(api(hr_admin), name, data, "parse"), 400, code)


def test_parse_enforces_the_row_limit():
    lines = "Name\r\n" + "\r\n".join(f"n{i}" for i in range(5001))
    with pytest.raises(ValidationFailed) as caught:
        importer.parse_upload("big.csv", lines.encode())
    assert caught.value.code == "TOO_MANY_ROWS"
    assert (
        len(
            importer.parse_upload(
                "ok.csv", ("Name\r\n" + "\r\n".join(f"n{i}" for i in range(5000))).encode()
            )["rows"]
        )
        == 5000
    )


def test_parse_without_a_file_is_a_validation_error(api, hr_admin, spec):
    resp = api(hr_admin).post(f"{BASE}/parse", {}, format="multipart")
    assert_problem(resp, 400, "VALIDATION_ERROR")


# --- validate -------------------------------------------------------------------------------------------


def test_validate_reports_each_row(api, hr_admin, spec):
    data = rows("Bolt", "Nut") + [
        {"name": "", "category": "z", "qty": "abc", "bornOn": "2026-01-01", "flagged": "maybe"}
    ]
    body = validate(api(hr_admin), data).json()
    assert [r["status"] for r in body["rows"]] == ["valid", "valid", "invalid"]
    errors = body["rows"][2]["errors"]
    assert set(errors) == {"name", "category", "qty", "bornOn", "flagged"}
    assert errors["bornOn"] == ["Use the date format DD-MM-YYYY."]
    assert ImportBatch.objects.get(pk=body["batchId"]).counts["valid"] == 2


def test_validate_flags_duplicates_in_the_file_and_in_the_database(api, hr_admin, company, spec):
    Widget.objects.create(company=company, name="Existing")
    body = validate(api(hr_admin), rows("Bolt", "BOLT", "existing")).json()
    assert [r["status"] for r in body["rows"]] == ["valid", "duplicate", "duplicate"]


def test_validate_accepts_snake_cased_keys_from_the_camel_parser(api, hr_admin, spec):
    data = [{"name": "Bolt", "born_on": "01-02-2026"}]  # "bornOn" arrives as "born_on"
    assert validate(api(hr_admin), data).json()["rows"][0]["status"] == "valid"


def test_cell_cleaning():
    cols = {c.key: c for c in widget_spec().columns}
    assert importer.clean_cell(cols["qty"], "1,234", None) == 1234
    assert importer.clean_cell(cols["qty"], "2.5", None) == 2.5
    assert importer.clean_cell(cols["flagged"], "Y", None) is True
    assert importer.clean_cell(cols["flagged"], "no", None) is False
    assert importer.clean_cell(cols["category"], "X", None) == "x"
    assert importer.clean_cell(cols["bornOn"], dt.datetime(2026, 11, 30), None) == "2026-11-30"
    assert importer.clean_cell(cols["name"], "  Bolt ", None) == "Bolt"
    assert importer.clean_cell(cols["qty"], "", None) is None
    with pytest.raises(ValueError):
        importer.clean_cell(cols["name"], "  ", None)
    email = ImportColumn("email", "Email", "email")
    assert importer.clean_cell(email, " A@B.co ", None) == "a@b.co"
    with pytest.raises(ValueError):
        importer.clean_cell(email, "nope", None)
    phone = ImportColumn("phone", "Phone", "phone")
    assert importer.clean_cell(phone, "98765 43210", None) == "+919876543210"
    with pytest.raises(ValueError):
        importer.clean_cell(phone, "123", None)
    with pytest.raises(ValueError):
        importer.clean_cell(cols["name"], "x" * 501, None)


def test_relation_column_matches_by_label_or_value(company):
    col = ImportColumn(
        "dept", "Department", "relation", choices=lambda ctx: [("id-1", "Audit"), ("id-2", "Tax")]
    )
    assert importer.clean_cell(col, "audit", None) == "id-1"
    assert importer.clean_cell(col, "id-2", None) == "id-2"
    with pytest.raises(ValueError):
        importer.clean_cell(col, "Legal", None)


# --- commit ---------------------------------------------------------------------------------------------


def commit(client, batch_id, indexes):
    return client.post(
        f"{BASE}/commit", {"batchId": batch_id, "rowIndexes": indexes}, format="json"
    )


def test_commit_creates_rows_through_the_spec_and_records_an_event(api, hr_admin, company, spec):
    client = api(hr_admin)
    batch_id = validate(client, rows("Bolt", "Nut")).json()["batchId"]
    body = commit(client, batch_id, [0, 1]).json()
    assert body["created"] == 2 and body["skippedDuplicate"] == 0 and body["failed"] == 0
    assert [r["status"] for r in body["rows"]] == ["created", "created"]
    assert Widget.objects.filter(company=company).count() == 2
    created = Widget.objects.get(name="Bolt")
    assert (
        body["rows"][0]["id"] == str(created.id) and created.qty == 3 and created.is_flagged is True
    )
    assert str(created.born_on) == "2026-02-01" and created.created_by_id == hr_admin.id
    event = Event.objects.get(event_type="import.committed")
    assert event.payload["import_batch_id"] == batch_id and event.payload["created"] == 2
    assert ImportBatch.objects.get(pk=batch_id).state == "committed"


def test_importing_the_same_file_twice_creates_nothing_new(api, hr_admin, company, spec):
    client = api(hr_admin)
    first = validate(client, rows("Bolt", "Nut")).json()
    commit(client, first["batchId"], [0, 1])
    again = validate(client, rows("Bolt", "Nut"))  # same file (same checksum)
    assert again.json()["batchId"] == first["batchId"]
    assert ImportBatch.objects.count() == 1
    second = commit(client, first["batchId"], [0, 1]).json()
    assert second["created"] == 0 and [r["status"] for r in second["rows"]] == [
        "created",
        "created",
    ]
    assert Widget.objects.filter(company=company).count() == 2
    assert (
        Event.objects.filter(event_type="import.committed").count() == 2
    )  # attempts are logged, rows are not repeated


def test_a_different_file_with_the_same_rows_skips_them_as_duplicates(api, hr_admin, company, spec):
    client = api(hr_admin)
    commit(client, validate(client, rows("Bolt"), "file-one").json()["batchId"], [0])
    body = validate(client, rows("Bolt", "Nut"), "file-two").json()
    assert [r["status"] for r in body["rows"]] == ["duplicate", "valid"]
    result = commit(client, body["batchId"], [0, 1]).json()
    assert result["created"] == 1 and result["skippedDuplicate"] == 1
    assert Widget.objects.filter(company=company).count() == 2


def test_duplicate_raised_by_the_create_service_is_skipped_not_failed(
    api, hr_admin, company, monkeypatch
):
    def commit_row(row, ctx, batch):
        raise DuplicateRow

    monkeypatch.setattr(
        importer, "all_specs", lambda: [widget_spec(commit_row=commit_row, exists=None)]
    )
    client = api(hr_admin)
    batch = validate(client, rows("Bolt")).json()["batchId"]
    assert commit(client, batch, [0]).json()["skippedDuplicate"] == 1


def test_domain_errors_from_the_service_fail_only_that_row(api, hr_admin, company, monkeypatch):
    from core.errors import ValidationFailed

    def commit_row(row, ctx, batch):
        if row["name"] == "Bad":
            raise ValidationFailed("No.", field_errors={"name": ["Not allowed."]})
        return Widget.objects.create(company=ctx.company, name=row["name"])

    monkeypatch.setattr(
        importer, "all_specs", lambda: [widget_spec(commit_row=commit_row, exists=None)]
    )
    client = api(hr_admin)
    batch = validate(client, rows("Good", "Bad", "Fine")).json()["batchId"]
    body = commit(client, batch, [0, 1, 2]).json()
    assert (body["created"], body["failed"]) == (2, 1)
    assert body["rows"][1] == {"index": 1, "status": "failed", "errors": {"name": ["Not allowed."]}}
    assert set(Widget.objects.values_list("name", flat=True)) == {"Good", "Fine"}


def test_invalid_rows_are_never_committed(api, hr_admin, company, spec):
    client = api(hr_admin)
    batch = validate(client, [{"name": ""}] + rows("Ok")).json()["batchId"]
    body = commit(client, batch, [0, 1]).json()
    assert (body["created"], body["failed"]) == (1, 1) and body["rows"][0]["status"] == "failed"
    assert commit(client, batch, [99]).json()["failed"] == 1  # unknown row index


def test_commit_only_the_chosen_rows(api, hr_admin, company, spec):
    client = api(hr_admin)
    batch = validate(client, rows("A", "B", "C")).json()["batchId"]
    assert commit(client, batch, [1]).json()["created"] == 1
    assert list(Widget.objects.values_list("name", flat=True)) == ["B"]
    assert commit(client, batch, [0, 2]).json()["created"] == 2  # the rest later


def test_a_failing_row_is_rolled_back_inside_its_savepoint(api, hr_admin, company, monkeypatch):
    def commit_row(row, ctx, batch):
        Widget.objects.create(company=ctx.company, name=row["name"])
        if row["name"] == "Boom":
            raise ValidationFailed("late failure")

    monkeypatch.setattr(
        importer, "all_specs", lambda: [widget_spec(commit_row=commit_row, exists=None)]
    )
    client = api(hr_admin)
    batch = validate(client, rows("One", "Boom", "Two")).json()["batchId"]
    commit(client, batch, [0, 1, 2])
    assert set(Widget.objects.values_list("name", flat=True)) == {"One", "Two"}


# --- permissions and scope -----------------------------------------------------------------------------


def test_permission_matrix_and_other_company(
    api, hr_admin, recruiter, tech_admin, outsider, company, spec
):
    for url in ("schema", "template"):
        assert api(hr_admin).get(f"{BASE}/{url}").status_code == 200
        assert api(tech_admin).get(f"{BASE}/{url}").status_code == 200
        assert_problem(api(recruiter).get(f"{BASE}/{url}"), 403, "FORBIDDEN")
    assert_problem(validate(api(recruiter), rows("A")), 403, "FORBIDDEN")
    assert_other_company_denied(api(outsider), "get", f"{BASE}/schema")
    assert_other_company_denied(
        api(outsider),
        "post",
        f"{BASE}/validate",
        {"filename": "x", "checksum": checksum(), "rows": rows("A")},
    )


def test_unknown_entity_is_404_and_anonymous_is_401(api, anon_api, hr_admin, spec):
    assert_problem(api(hr_admin).get("/api/v1/c/vdtc/imports/nope/schema"), 404, "NOT_FOUND")
    assert_problem(anon_api.get(f"{BASE}/schema"), 401, "NOT_AUTHENTICATED")


def test_a_batch_belongs_to_its_company_and_entity(
    api, hr_admin, make_user, other_company, spec, monkeypatch
):
    batch = validate(api(hr_admin), rows("A")).json()["batchId"]
    other_admin = make_user(company=other_company, roles=["hr_admin"])
    resp = api(other_admin).post(
        "/api/v1/c/vite/imports/widgets/commit",
        {"batchId": batch, "rowIndexes": [0]},
        format="json",
    )
    assert_problem(resp, 404, "NOT_FOUND")


def test_validate_input_is_checked(api, hr_admin, spec):
    client = api(hr_admin)
    assert_problem(
        client.post(
            f"{BASE}/validate",
            {"filename": "x", "checksum": "short", "rows": rows("A")},
            format="json",
        ),
        400,
        "VALIDATION_ERROR",
    )
    assert_problem(
        client.post(
            f"{BASE}/validate", {"filename": "x", "checksum": checksum(), "rows": []}, format="json"
        ),
        400,
        "VALIDATION_ERROR",
    )
    too_many = [{"name": f"n{i}"} for i in range(5001)]
    assert_problem(
        client.post(
            f"{BASE}/validate",
            {"filename": "x", "checksum": checksum(), "rows": too_many},
            format="json",
        ),
        400,
        "TOO_MANY_ROWS",
    )


def test_global_scope_endpoints(api, tech_admin, hr_admin, monkeypatch):
    def commit_row(row, ctx, batch):
        assert ctx.company is None and ctx.source == "import"
        return Secret.objects.create(label=row["label"])

    spec = ImportSpec(
        entity="things", scope="global", permission="users.manage",
        columns=[ImportColumn("label", "Label", "text", required=True, example="A")],
        natural_key=lambda row, ctx: (row["label"],), commit_row=commit_row,
    )  # fmt: skip
    monkeypatch.setattr(importer, "all_specs", lambda: [spec])
    client = api(tech_admin)
    assert client.get(f"{GLOBAL}/schema").json()["entity"] == "things"
    body = client.post(
        f"{GLOBAL}/validate",
        {"filename": "t.csv", "checksum": checksum("g"), "rows": [{"label": "A"}, {"label": "A"}]},
        format="json",
    ).json()
    assert [r["status"] for r in body["rows"]] == ["valid", "duplicate"]
    result = client.post(
        f"{GLOBAL}/commit", {"batchId": body["batchId"], "rowIndexes": [0, 1]}, format="json"
    ).json()
    assert (
        result["created"] == 1 and result["skippedDuplicate"] == 1 and Secret.objects.count() == 1
    )
    assert ImportBatch.objects.get().company_id is None
    assert_problem(api(hr_admin).get(f"{GLOBAL}/schema"), 403, "FORBIDDEN")
    assert_event("import.committed")


# --- redact_row: sensitive columns never reach ImportBatch.rows (U19) ---------------------------


def test_redact_row_keeps_plain_values_out_of_the_batch_and_commit_gets_the_redacted_row(
    api, hr_admin, company, monkeypatch
):
    seen = []

    def redact(values):
        return {"name": hashlib.md5((values.get("name") or "").encode()).hexdigest()[:8]}

    def commit_row(row, ctx, batch):
        seen.append(row)
        return Widget.objects.create(company=ctx.company, name=row["name"], created_by=ctx.user)

    s = widget_spec(redact_row=redact, commit_row=commit_row)
    monkeypatch.setattr(importer, "all_specs", lambda: [s])
    client = api(hr_admin)
    body = validate(client, rows("Secretname")).json()
    stored = ImportBatch.objects.get(pk=body["batchId"])
    assert "Secretname" not in str(stored.rows) and "Secretname" not in stored.checksum
    assert len(stored.checksum) == 64
    # the same rows give the same batch (keyed checksum is stable), other rows another batch
    assert validate(client, rows("Secretname")).json()["batchId"] == body["batchId"]
    assert validate(client, rows("Othername")).json()["batchId"] != body["batchId"]
    assert commit(client, body["batchId"], [0]).json()["created"] == 1
    assert seen == [stored.rows[0]["values"]] and "Secretname" not in str(seen)
    assert (
        importer.batch_checksum(s, [{"name": "x"}])
        != hashlib.sha256(
            importer.json.dumps(
                {"entity": "widgets", "rows": [{"name": "x"}]},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
    )


def test_specs_without_redact_row_store_values_as_before(api, hr_admin, spec):
    body = validate(api(hr_admin), rows("Bolt")).json()
    assert ImportBatch.objects.get(pk=body["batchId"]).rows[0]["values"]["name"] == "Bolt"
