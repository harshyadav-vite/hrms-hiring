"""Question import F09: parse an Excel or CSV sheet into sections, writing nothing (U13 C2)."""

import io
import re
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook

from apps.forms import form_import
from apps.forms.engine import default_application_schema, validate_schema
from apps.forms.models import Form, FormTemplate
from core.models import Event
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/form-imports"
HEADER = ["section", "type", "label", "required", "options", "help", "validation"]
ID_RE = re.compile(r"^[sqo][a-z0-9]{5,23}$")


def xlsx(rows, header=HEADER):
    book = Workbook()
    sheet = book.active
    if header is not None:
        sheet.append(header)
    for row in rows:
        sheet.append(row)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def upload(client, content, name="questions.xlsx", **data):
    data.setdefault("kind", "application")
    return client.post(
        f"{BASE}/parse",
        {"file": SimpleUploadedFile(name, content), **data},
        format="multipart",
    )


def parse(client, rows, **kwargs):
    resp = upload(client, xlsx(rows), **kwargs)
    assert resp.status_code == 200, resp.content
    return resp.json()


def items(body):
    return [q for s in body["sections"] for q in s["items"]]


# --- types ----------------------------------------------------------------------------------------

ALIASES = {
    "short_text": ["Short answer", "short_text", "Short text", "Text"],
    "paragraph": ["Paragraph", "Long answer"],
    "multiple_choice": ["Multiple choice", "multiple_choice", "Radio"],
    "checkboxes": ["Checkboxes", "Checkbox", "Multi select"],
    "dropdown": ["Dropdown", "Drop-down", "Select"],
    "yes_no": ["Yes/No", "yes_no", "Yes or no"],
    "number": ["Number"],
    "date": ["Date"],
    "linear_scale": ["Linear scale", "Rating"],
    "file": ["File upload", "File", "Upload"],
    "link": ["Link", "URL"],
    "education": ["Education"],
    "experience": ["Work experience", "Experience"],
    "compensation": ["Compensation", "Expected CTC"],
}


def test_every_type_name_and_alias_is_understood(api, hr_admin):
    rows = []
    expected = []
    for qtype, names in ALIASES.items():
        for name in names:
            opts = "A; B" if qtype in form_import.CHOICE else ""
            rows.append(["Everything", name, f"Q {name}", "yes", opts, "", ""])
            expected.append(qtype)
    body = parse(api(hr_admin), rows)
    assert [r["ok"] for r in body["rows"]] == [True] * len(rows), body["rows"]
    assert [q["type"] for q in items(body)] == expected
    assert set(ALIASES) == set(form_import.QUESTION_TYPES)


def test_the_sections_are_a_valid_form_with_new_ids(api, hr_admin):
    rows = [
        ["A", "short_text", "One", "yes", "", "", ""],
        ["B", "dropdown", "Two", "no", "x;y", "", ""],
        ["A", "date", "Three", "", "", "", ""],
    ]
    body = parse(api(hr_admin), rows)
    assert [s["title"] for s in body["sections"]] == ["A", "B"]  # grouped by name, first-seen order
    assert [len(s["items"]) for s in body["sections"]] == [2, 1]
    ids = [s["id"] for s in body["sections"]] + [q["id"] for q in items(body)]
    ids += [o["id"] for q in items(body) for o in q.get("options", [])]
    assert all(ID_RE.match(i) for i in ids) and len(set(ids)) == len(ids)
    schema = default_application_schema("Declaration")
    schema["sections"] += body["sections"]
    assert validate_schema(schema, kind="application") == []


def test_ids_in_the_file_never_reach_the_result(api, hr_admin):
    body = parse(api(hr_admin), [["qfullname", "short_text", "Sneaky", "yes", "", "", ""]])
    assert body["sections"][0]["id"] != "qfullname"
    assert items(body)[0]["id"] != "qfullname" and "system" not in items(body)[0]


def test_options_are_split_trimmed_and_other_becomes_the_other_box(api, hr_admin):
    rows = [
        ["S", "multiple_choice", "Notice", "yes", " Immediate ;15 days;; 30 days ;Other", "", ""],
        ["S", "checkboxes", "Skills", "no", "Tally;Excel;Other", "", ""],
    ]
    body = parse(api(hr_admin), rows)
    first, second = items(body)
    assert [o["label"] for o in first["options"]] == ["Immediate", "15 days", "30 days"]
    assert first["allowOther"] is True
    assert [o["label"] for o in second["options"]] == ["Tally", "Excel", "Other"]
    assert "allowOther" not in second
    assert first["required"] is True and second["required"] is False


def test_validation_pairs_become_validation_settings_with_defaults(api, hr_admin):
    rows = [
        [
            "S",
            "short_text",
            "Code",
            "yes",
            "",
            "",
            "maxLength=10;pattern=^[A-Z]+$;patternMessage=Capitals only",
        ],
        ["S", "number", "Age", "no", "", "", "min=18;max=60;decimals=0"],
        ["S", "file", "Cert", "no", "", "", "accept=PDF,jpeg;maxSizeMb=8;maxFiles=2"],
        ["S", "date", "Start", "no", "", "", "minDate=01-04-2026;maxDate=2027-03-31"],
        ["S", "paragraph", "About", "no", "", "", ""],
        ["S", "linear_scale", "Rate", "no", "", "", "scale_max=10;minLabel=Poor"],
    ]
    body = parse(api(hr_admin), rows)
    assert all(r["ok"] for r in body["rows"]), body["rows"]
    code, age, cert, start, about, rate = items(body)
    assert code["validation"] == {
        "maxLength": 10,
        "pattern": "^[A-Z]+$",
        "patternMessage": "Capitals only",
    }
    assert age["validation"] == {"min": 18, "max": 60, "decimals": 0}
    assert cert["validation"] == {"accept": ["pdf", "jpg"], "maxSizeMb": 8, "maxFiles": 2}
    assert start["validation"] == {"minDate": "2026-04-01", "maxDate": "2027-03-31"}
    assert about["validation"] == {"maxLength": 2000}
    assert rate["validation"] == {"scaleMax": 10, "minLabel": "Poor"}


def test_compensation_is_sensitive_pii(api, hr_admin):
    q = items(parse(api(hr_admin), [["S", "compensation", "Expected CTC", "", "", "", ""]]))[0]
    assert q["pii"] == "sensitive_pii"


def test_a_blank_section_repeats_the_one_above_and_the_first_gets_a_name(api, hr_admin):
    body = parse(
        api(hr_admin),
        [["", "short_text", "One", "", "", "", ""], ["", "date", "Two", "", "", "", ""]],
    )
    assert [s["title"] for s in body["sections"]] == ["Questions"]
    assert len(body["sections"][0]["items"]) == 2


# --- row errors -----------------------------------------------------------------------------------


def test_bad_rows_get_errors_and_good_rows_still_import(api, hr_admin):
    rows = [
        ["S", "teleport", "Bad type", "", "", "", ""],
        ["S", "short_text", "Good", "yes", "", "", ""],
        ["S", "dropdown", "No options", "", "", "", ""],
        ["S", "short_text", "", "", "", "", ""],
        ["S", "short_text", "Bad required", "maybe", "", "", ""],
        ["S", "short_text", "Options on text", "", "a;b", "", ""],
        ["S", "short_text", "Unknown key", "", "", "", "colour=red"],
        ["S", "number", "Bad number", "", "", "", "min=abc"],
        ["S", "short_text", "Bad pair", "", "", "", "maxLength"],
        ["S", "short_text", "Pattern", "", "", "", "pattern=(a+)+"],
        ["S", "short_text", "Too long", "", "", "", "maxLength=20000"],
        ["S", "file", "Bad accept", "", "", "", "accept=exe"],
    ]
    body = parse(api(hr_admin), rows)
    verdict = {r["index"]: r for r in body["rows"]}
    assert [verdict[i]["ok"] for i in range(1, 13)] == [
        False, True, False, False, False, False, False, False, False, False, False, False
    ]  # fmt: skip
    assert "Teleport" not in verdict[1]["errors"][0] and "teleport" in verdict[1]["errors"][0]
    assert any("option" in e for e in verdict[3]["errors"])
    assert any("Label" in e for e in verdict[4]["errors"])
    assert any("yes or no" in e for e in verdict[5]["errors"])
    assert any("not a known setting" in e for e in verdict[7]["errors"])
    assert verdict[10]["errors"]  # the engine refuses the pattern
    assert [q["label"] for q in items(body)] == ["Good"]
    assert body["imported"] == 1 and body["skipped"] == 11


def test_a_checklist_import_allows_only_checklist_types(api, hr_admin):
    rows = [
        ["Identity", "file", "PAN card", "yes", "", "Scan", "accept=pdf,jpg;maxSizeMb=5"],
        ["Identity", "paragraph", "Notes", "", "", "", ""],
        ["Identity", "short_text", "UAN", "", "", "", ""],
    ]
    body = parse(api(hr_admin), rows, kind="checklist")
    assert [r["ok"] for r in body["rows"]] == [True, False, True]
    assert "checklist" in body["rows"][1]["errors"][0]
    assert items(body)[0]["validation"]["accept"] == ["pdf", "jpg"]


def test_file_size_limit_in_a_checklist_row(api, hr_admin):
    body = parse(
        api(hr_admin), [["S", "file", "Big", "", "", "", "maxSizeMb=11"]], kind="checklist"
    )
    assert body["rows"][0]["ok"] is False and body["sections"] == []


# --- safety ---------------------------------------------------------------------------------------


def test_formula_looking_cells_stay_plain_text_and_nothing_is_evaluated(api, hr_admin):
    rows = [
        [
            "=1+1",
            "short_text",
            '=HYPERLINK("http://evil","x")',
            "yes",
            "",
            "+cmd|' /C calc'!A0",
            "",
        ],
        ["S", "dropdown", "@SUM(1,1)", "", "=A1;-2+3;@x", "", ""],
    ]
    body = parse(api(hr_admin), rows)
    assert all(r["ok"] for r in body["rows"])
    first, second = items(body)
    assert first["label"] == '=HYPERLINK("http://evil","x")'  # text, not the value of a formula
    assert first["help"] == "+cmd|' /C calc'!A0"
    assert body["sections"][0]["title"] == "=1+1"
    assert [o["label"] for o in second["options"]] == ["=A1", "-2+3", "@x"]


def test_control_characters_are_removed(api, hr_admin):
    csv = (
        "section,type,label" + chr(10) + "S,short_text,Name" + chr(27) + chr(7) + " here!" + chr(10)
    )
    body = upload(api(hr_admin), csv.encode(), "q.csv").json()
    assert items(body)[0]["label"] == "Name here!"


def test_nothing_is_written(api, hr_admin, company):
    parse(api(hr_admin), [["S", "short_text", "One", "", "", "", ""]])
    assert (Form.objects.count(), FormTemplate.objects.count()) == (0, 0)
    assert not Event.objects.filter(event_type__startswith="forms.").exists()


def test_too_many_rows_and_oversized_labels(api, hr_admin):
    rows = [["S", "short_text", f"Q{i}", "", "", "", ""] for i in range(201)]
    assert_problem(upload(api(hr_admin), xlsx(rows)), 400, "TOO_MANY_ROWS")
    body = parse(api(hr_admin), [["S", "short_text", "x" * 501, "", "", "", ""]])
    assert body["rows"][0]["ok"] is False and "500" in body["rows"][0]["errors"][0]


def test_more_than_the_section_cap_is_reported_per_row(api, hr_admin):
    rows = [[f"Section {i}", "short_text", f"Q{i}", "", "", "", ""] for i in range(52)]
    body = parse(api(hr_admin), rows)
    assert len(body["sections"]) == 49
    assert [r["ok"] for r in body["rows"]].count(False) == 3


def test_files_that_are_not_real_spreadsheets_are_refused(api, hr_admin):
    client = api(hr_admin)
    assert_problem(upload(client, b"not a workbook", "q.xlsx"), 400, "FILE_CONTENT_MISMATCH")
    assert_problem(upload(client, b"", "q.xlsx"), 400, "FILE_EMPTY")
    assert_problem(upload(client, b"a,b", "q.txt"), 400, "FILE_TYPE_NOT_ALLOWED")
    assert_problem(upload(client, b"x" * (5 * 1024 * 1024 + 1), "q.csv"), 400, "FILE_TOO_LARGE")
    assert_problem(
        client.post(f"{BASE}/parse", {"kind": "application"}, format="multipart"),
        400,
        "VALIDATION_ERROR",
    )


def test_a_zip_bomb_is_refused_before_it_is_opened(api, hr_admin):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"0" * (60 * 1024 * 1024))
    assert len(buf.getvalue()) < 5 * 1024 * 1024
    assert_problem(upload(api(hr_admin), buf.getvalue()), 400, "FILE_TOO_LARGE")


def test_missing_type_or_label_column_is_refused(api, hr_admin):
    resp = upload(api(hr_admin), xlsx([["S", "x"]], header=["section", "colour"]))
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_csv_and_flexible_headers(api, hr_admin):
    csv = "Section,Question Type,Question,Mandatory,Choices\nA,Short answer,Name of firm,yes,\nA,Dropdown,Mode,no,Phone;Email\n"
    resp = upload(api(hr_admin), csv.encode(), "q.csv")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert [q["type"] for q in items(body)] == ["short_text", "dropdown"]
    assert [o["label"] for o in items(body)[1]["options"]] == ["Phone", "Email"]


def test_the_untouched_example_row_of_the_template_is_ignored(api, hr_admin):
    client = api(hr_admin)
    content = client.get(f"{BASE}/template?kind=application").content
    body = upload(client, content).json()
    assert body["sections"] == [] and body["rows"] == []


# --- template download and permissions -----------------------------------------------------------


def test_template_download_is_a_real_workbook(api, hr_admin):
    resp = api(hr_admin).get(f"{BASE}/template?kind=application")
    assert resp.status_code == 200
    assert resp["Content-Type"].startswith("application/vnd.openxmlformats")
    assert (
        "attachment" in resp["Content-Disposition"] and resp["Cache-Control"] == "private, no-store"
    )
    book = load_workbook(io.BytesIO(resp.content))
    assert book.sheetnames[0] == "Questions"
    assert [c.value for c in book["Questions"][1]] == HEADER
    text = " ".join(str(c.value) for row in book["Columns"].iter_rows() for c in row)
    assert "multiple_choice" in text
    checklist = load_workbook(
        io.BytesIO(api(hr_admin).get(f"{BASE}/template?kind=checklist").content)
    )
    assert "paragraph" not in " ".join(
        str(c.value) for row in checklist["Columns"].iter_rows() for c in row
    )


def test_template_cells_with_dangerous_leading_characters_are_escaped():
    assert form_import._safe_cell("=SUM(A1)") == "'=SUM(A1)"
    assert form_import._safe_cell("@x") == "'@x" and form_import._safe_cell("plain") == "plain"


def test_permissions(api, hr_admin, recruiter, hiring_manager, panel_user, outsider):
    # forms.edit: hr_admin, recruiter, hiring_manager; checklists.manage: hr_admin, hiring_manager
    for kind, allowed in (
        ("application", [hr_admin, recruiter, hiring_manager]),
        ("checklist", [hr_admin, hiring_manager]),
    ):
        denied = [panel_user, outsider] + ([recruiter] if kind == "checklist" else [])
        assert_permission_matrix(
            f"{BASE}/template?kind={kind}", "get", allowed=allowed, denied=denied
        )
        assert_permission_matrix(
            f"{BASE}/parse",
            "post",
            allowed=[],
            denied=denied,
            data_factory=lambda u, k=kind: {"kind": k},
        )
    assert_other_company_denied(api(outsider), "get", f"{BASE}/template")
