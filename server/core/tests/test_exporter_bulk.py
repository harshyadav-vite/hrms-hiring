import csv
import datetime as dt
import io
import re

import pytest
from django.urls import include, path
from openpyxl import load_workbook

from core import bulk, exporter
from core import urls as core_urls
from core.errors import StateNotAllowed, ValidationFailed
from core.exporter import ExportColumn, ListExportView, escape_cell, export_response
from core.filters import EnumFilter, FilterSpec
from core.models import Document, Event, JobRun
from core.testing.asserts import assert_event, assert_problem
from core.tests.models import Widget

pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]

COLUMNS = [
    ExportColumn("name", "Name"),
    ExportColumn("qty", "Qty", "number"),
    ExportColumn("price", "Salary", "money"),
    ExportColumn("born", "Born", "date"),
    ExportColumn("due", "Due", "datetime"),
]


class WidgetExport(ListExportView):
    permission = "masters.view"
    screen = "Applicants"
    columns = COLUMNS
    filter_spec = FilterSpec(
        fields={"category": EnumFilter("category")},
        search=["name"],
        sort={"name": "name"},
        default_sort="name",
    )

    def get_queryset(self, ctx):
        return Widget.objects.filter(company=ctx.company)

    def row(self, obj, ctx):
        return {
            "name": obj.name, "qty": obj.qty, "price": obj.price, "born": obj.born_on, "due": obj.due_at,
        }  # fmt: skip


urlpatterns = [
    path("api/v1/c/<slug:company>/widgets/export", WidgetExport.as_view()),
    path("api/v1/c/<slug:company>/", include(core_urls.company_urlpatterns)),
]
URL = "/api/v1/c/vdtc/widgets/export"


def sheet_of(resp):
    return load_workbook(io.BytesIO(resp.content)).active


# --- formula escaping ---------------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["=cmd()", "+1+1", "-2", "@SUM(A1)", "\tx", "\rx"])
def test_dangerous_text_is_prefixed(raw):
    assert escape_cell(raw) == "'" + raw


@pytest.mark.parametrize("raw", ["plain", "a=b", "", None, 5, "Ravi"])
def test_safe_values_are_untouched(raw):
    assert escape_cell(raw) == raw


def test_xlsx_and_csv_escape_formulas(api, hr_admin, company):
    Widget.objects.create(company=company, name="=cmd()|' /C calc'!A0")
    Widget.objects.create(company=company, name="@evil")
    xlsx = sheet_of(api(hr_admin).get(URL))
    values = [row[0].value for row in xlsx.iter_rows(min_row=2)]
    assert "'=cmd()|' /C calc'!A0" in values and "'@evil" in values
    text = api(hr_admin).get(URL + "?format=csv").content.decode("utf-8-sig")
    assert "'=cmd()" in text and "'@evil" in text


# --- file names, types, formats -----------------------------------------------------------------------


def test_file_name_pattern(api, hr_admin, freeze_ist):
    freeze_ist("30-11-2026 14:05")
    resp = api(hr_admin).get(URL)
    assert (
        resp["Content-Disposition"] == 'attachment; filename="Applicants_VDTC_30-11-2026_1405.xlsx"'
    )
    assert re.match(
        r"^Applicants_VDTC_\d{2}-\d{2}-\d{4}_\d{4}\.csv$",
        exporter.export_filename("applicants", "VDTC", "csv"),
    )
    assert (
        exporter.export_filename(
            "Send log!", "VITE", "xlsx", dt.datetime(2026, 12, 31, 20, 0, tzinfo=dt.UTC)
        )
        == "SendLog_VITE_01-01-2027_0130.xlsx"
    )
    assert resp["Cache-Control"] == "private, no-store"


def test_xlsx_cells_are_real_dates_numbers_and_money(api, hr_admin, company):
    from decimal import Decimal

    Widget.objects.create(
        company=company, name="Row", qty=7, price=Decimal("600000"), born_on=dt.date(2026, 11, 30),
        due_at=dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.UTC),
    )  # fmt: skip
    sheet = sheet_of(api(hr_admin).get(URL))
    assert [c.value for c in sheet[1]] == ["Name", "Qty", "Salary", "Born", "Due"]
    name, qty, money, born, due = sheet[2]
    assert qty.value == 7 and qty.data_type == "n"
    assert money.value == 600000 and money.data_type == "n" and "##" in money.number_format
    assert born.data_type == "d" and born.number_format == "DD-MM-YYYY"
    assert born.value == dt.datetime(2026, 11, 30)
    assert due.data_type == "d" and due.value == dt.datetime(
        2026, 11, 30, 14, 30
    )  # IST, no zone in Excel
    assert "AM/PM" in due.number_format
    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == "A1:E2"


def test_csv_has_bom_and_formatted_dates(api, hr_admin, company):
    Widget.objects.create(
        company=company,
        name="Row",
        born_on=dt.date(2026, 11, 30),
        due_at=dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.UTC),
    )
    resp = api(hr_admin).get(URL + "?format=csv")
    assert resp["Content-Type"].startswith("text/csv") and resp.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert rows[0] == ["Name", "Qty", "Salary", "Born", "Due"]
    assert rows[1][3] == "30-11-2026" and rows[1][4] == "30-11-2026 02:30 PM"


def test_column_selection_filters_search_and_sort(api, hr_admin, company):
    for name, cat in (("Bolt", "x"), ("Nut", "y"), ("Washer", "x")):
        Widget.objects.create(company=company, name=name, category=cat)
    sheet = sheet_of(api(hr_admin).get(URL + "?columns=name&category=x&sort=-name"))
    assert [c.value for c in sheet[1]] == ["Name"]
    assert [r[0].value for r in sheet.iter_rows(min_row=2)] == ["Washer", "Bolt"]
    searched = sheet_of(api(hr_admin).get(URL + "?search=nut"))
    assert [r[0].value for r in searched.iter_rows(min_row=2)] == ["Nut"]


def test_bad_columns_and_format_are_400(api, hr_admin):
    assert_problem(api(hr_admin).get(URL + "?columns=name,secret"), 400, "VALIDATION_ERROR")
    assert_problem(api(hr_admin).get(URL + "?format=pdf"), 400, "VALIDATION_ERROR")


def test_permission_and_company_scoping(
    api, hr_admin, panel_user, outsider, tech_admin, company, other_company
):
    Widget.objects.create(company=company, name="Mine")
    Widget.objects.create(company=other_company, name="Theirs")
    sheet = sheet_of(api(tech_admin).get(URL))
    assert [r[0].value for r in sheet.iter_rows(min_row=2)] == ["Mine"]  # only this company's rows
    assert api(panel_user).get(URL).status_code == 200  # masters.view
    assert_problem(api(outsider).get(URL), 403, "COMPANY_ACCESS_DENIED")


def test_export_records_an_event_without_search_text(api, hr_admin, company):
    Widget.objects.create(company=company, name="Ravi")
    api(hr_admin).get(URL + "?search=9876543210&category=x&pageSize=50&format=csv&columns=name")
    event = Event.objects.get(event_type="export.downloaded")
    assert event.payload["screen"] == "Applicants" and event.payload["row_count"] == 0
    assert event.payload["filters"] == {"search": "[redacted]", "category": "x"}
    assert event.payload["format"] == "csv" and event.actor_id == hr_admin.id
    assert "9876543210" not in str(event.payload)


# --- large exports ---------------------------------------------------------------------------------------


@pytest.fixture
def small_threshold(monkeypatch):
    monkeypatch.setattr(exporter, "ASYNC_THRESHOLD", 3)


def test_large_export_becomes_a_job_document_and_notification(
    api, hr_admin, company, small_threshold, on_commit
):
    from apps.notifications.models import Notification

    for i in range(5):
        Widget.objects.create(company=company, name=f"w{i}")
    with on_commit():
        resp = api(hr_admin).get(URL)
    assert resp.status_code == 202
    run = JobRun.objects.get(pk=resp.json()["jobRunId"])
    assert run.state == "ok" and run.counts["rows"] == 5 and run.triggered_by_id == hr_admin.id
    document = Document.objects.get(pk=run.counts["document_id"])
    assert document.owner_type == "export" and document.uploaded_by_id == hr_admin.id
    assert re.match(r"^Applicants_VDTC_.*\.xlsx$", document.original_filename)
    note = Notification.objects.get(user=hr_admin, type="export.ready")
    assert str(document.id) in note.link and note.company_id == company.id
    # only the person who asked can download it
    download = api(hr_admin).get(f"/api/v1/c/vdtc/documents/{document.id}/download")
    assert download.status_code == 200
    from core.storage import read_bytes

    assert load_workbook(io.BytesIO(read_bytes(document))).active.max_row == 6
    assert_event("export.downloaded", count=1)


def test_large_export_job_runs_twice_harmlessly(api, hr_admin, company, small_threshold, on_commit):
    from core.tasks import run_export

    for i in range(4):
        Widget.objects.create(company=company, name=f"w{i}")
    with on_commit():
        run_id = api(hr_admin).get(URL).json()["jobRunId"]
    run_export(job_run_id=run_id)
    assert Document.objects.filter(owner_type="export").count() == 1


def test_export_documents_are_private_to_the_requester(
    api, hr_admin, recruiter, company, small_threshold, on_commit
):
    for i in range(4):
        Widget.objects.create(company=company, name=f"w{i}")
    with on_commit():
        run_id = api(hr_admin).get(URL).json()["jobRunId"]
    document = Document.objects.get(pk=JobRun.objects.get(pk=run_id).counts["document_id"])
    assert_problem(
        api(recruiter).get(f"/api/v1/c/vdtc/documents/{document.id}/download"), 403, "FORBIDDEN"
    )


def test_generic_export_response_over_the_threshold(hr_admin, company, small_threshold, ctx_for):
    ctx = ctx_for(hr_admin, company)
    rows = [{"name": f"r{i}"} for i in range(5)]
    request = None  # a worker-side caller has no request
    resp = export_response(
        rows=rows,
        columns=[ExportColumn("name", "Name")],
        screen="Notes",
        ctx=ctx,
        request=request,
        fmt="xlsx",
    )
    assert resp.status_code == 202 and "job_run_id" in resp.data
    with pytest.raises(ValidationFailed):
        export_response(rows=[], columns=[], screen="x", ctx=ctx, request=request, fmt="pdf")  # type: ignore[arg-type]


# --- security review: L1 and L5 ------------------------------------------------------------------------------


def test_search_text_is_not_stored_in_the_saved_job_but_still_filters(
    api, hr_admin, company, small_threshold, on_commit
):
    for name in ("Ravi 1", "Ravi 2", "Ravi 3", "Ravi 4", "Ravi 5", "Meena", "Anil", "Sunita"):
        Widget.objects.create(company=company, name=name)
    with on_commit():
        resp = api(hr_admin).get(URL + "?search=Ravi&q=9876543210&category=")
    assert resp.status_code == 202
    run = JobRun.objects.get(pk=resp.json()["jobRunId"])
    assert "Ravi" not in str(run.counts) and "9876543210" not in str(run.counts)
    assert "search" not in run.counts["query"] and "q=" not in run.counts["query"]
    assert run.counts["secret"] and "Ravi" not in run.counts["secret"]  # encrypted, not readable
    from core.storage import read_bytes

    sheet = load_workbook(
        io.BytesIO(read_bytes(Document.objects.get(pk=run.counts["document_id"])))
    ).active
    assert sorted(r[0].value for r in sheet.iter_rows(min_row=2)) == [
        "Ravi 1",
        "Ravi 2",
        "Ravi 3",
        "Ravi 4",
        "Ravi 5",
    ]  # still filtered
    assert "Ravi" not in str(
        Event.objects.filter(event_type="export.downloaded").values_list("payload", flat=True)
    )


def test_split_and_join_query_round_trip():
    from django.http import QueryDict

    clean, secret = exporter.split_query(QueryDict("search=a%40b.com&category=x&q=1&sort=name"))
    assert "a%40b.com" not in clean and "search" not in clean and "q=" not in clean
    assert QueryDict(clean).get("category") == "x" and QueryDict(clean).get("sort") == "name"
    joined = exporter.join_query(clean, secret)
    assert (
        joined.get("search") == "a@b.com"
        and joined.get("q") == "1"
        and joined.get("category") == "x"
    )
    assert exporter.split_query(QueryDict("category=x"))[1] == ""


def test_large_export_checks_the_permission_again_in_the_worker(
    api, hr_admin, company, small_threshold, monkeypatch
):
    from apps.accounts.models import CompanyMembership
    from core.tasks import run_export

    for i in range(5):
        Widget.objects.create(company=company, name=f"w{i}")
    monkeypatch.setattr(WidgetExport, "permission", "masters.manage")  # HR admin holds it...
    resp = api(hr_admin).get(URL)  # queued, not run (no commit hook in this test)
    assert resp.status_code == 202
    CompanyMembership.objects.filter(user=hr_admin, company=company).update(
        roles=["recruiter"]
    )  # ...until now
    run_export(job_run_id=resp.json()["jobRunId"])
    run = JobRun.objects.get(pk=resp.json()["jobRunId"])
    assert run.state == "failed" and run.error == "FORBIDDEN"
    assert not Document.objects.filter(owner_type="export").exists()
    run_export(job_run_id=str(run.id))  # a failed job stays failed: running twice is harmless
    assert JobRun.objects.get(pk=run.id).state == "failed"


# --- bulk ---------------------------------------------------------------------------------------------------


def reject_row(item, ctx):
    if item == "bad":
        raise StateNotAllowed("Already closed.")
    Widget.objects.create(company=ctx.company, name=f"done-{item}")


def test_run_bulk_collects_per_row_results_and_one_event(hr_admin, company, ctx_for):
    ctx = ctx_for(hr_admin, company)
    result = bulk.run_bulk(["a", "bad", "c"], reject_row, ctx, "tests.thing.closed")
    assert result["succeeded"] == 2 and result["failed"] == 1
    assert result["results"][1] == {
        "id": "bad",
        "ok": False,
        "code": "STATE_NOT_ALLOWED",
        "detail": "Already closed.",
    }
    assert set(Widget.objects.values_list("name", flat=True)) == {"done-a", "done-c"}
    event = Event.objects.get(event_type="tests.thing.closed")
    assert (
        event.payload["succeeded"] == 2
        and event.payload["failed"] == 1
        and event.payload["ids"] == ["a", "bad", "c"]
    )
    assert_event("tests.thing.closed", count=1)  # one event for the whole action


def test_each_row_has_its_own_savepoint(hr_admin, company, ctx_for):
    def half_done(item, ctx):
        Widget.objects.create(company=ctx.company, name=f"half-{item}")
        if item == "x":
            raise ValidationFailed("late failure")

    result = bulk.run_bulk(
        ["w", "x", "y"], half_done, ctx_for(hr_admin, company), "tests.thing.closed"
    )
    assert (result["succeeded"], result["failed"]) == (2, 1)
    assert set(Widget.objects.values_list("name", flat=True)) == {"half-w", "half-y"}


def test_unexpected_errors_fail_one_row_not_the_batch(hr_admin, company, ctx_for):
    def explode(item, ctx):
        if item == "b":
            raise RuntimeError("secret internals")
        return None

    result = bulk.run_bulk(
        ["a", "b", "c"], explode, ctx_for(hr_admin, company), "tests.thing.closed"
    )
    assert result["succeeded"] == 2 and result["results"][1]["code"] == "INTERNAL_ERROR"
    assert "secret" not in str(result)


def test_per_row_permission(hr_admin, company, ctx_for):
    result = bulk.run_bulk(
        ["mine", "theirs"], reject_row, ctx_for(hr_admin, company), "tests.thing.closed",
        row_permission=lambda item, ctx: item == "mine",
    )  # fmt: skip
    assert result["results"][1]["code"] == "FORBIDDEN" and Widget.objects.count() == 1


def test_event_ids_are_capped(hr_admin, company, ctx_for):
    ids = [f"i{n}" for n in range(150)]
    bulk.run_bulk(ids, lambda item, ctx: None, ctx_for(hr_admin, company), "tests.thing.closed")
    assert len(Event.objects.get(event_type="tests.thing.closed").payload["ids"]) == 100


def test_over_500_rows_runs_as_a_celery_job(hr_admin, company, ctx_for, on_commit):
    ctx = ctx_for(hr_admin, company)
    ids = [f"n{n}" for n in range(501)]
    with on_commit():
        result = bulk.run_bulk(ids, reject_row, ctx, "tests.thing.closed")
    assert result["results"] == [] and result["jobRunId"]
    run = JobRun.objects.get(pk=result["jobRunId"])
    assert run.state == "ok" and run.counts["succeeded"] == 501 and run.counts["failed"] == 0
    assert Widget.objects.count() == 501
    assert Event.objects.get(event_type="tests.thing.closed").source == "celery"


def test_large_bulk_needs_a_module_level_function(hr_admin, company, ctx_for):
    with pytest.raises(ValueError):
        bulk.run_bulk(list(range(501)), lambda item, ctx: None, ctx_for(hr_admin, company), "x.y.z")


def test_resolve_selection(company, other_company):
    from core.filters import TextFilter

    mine = [Widget.objects.create(company=company, name=n) for n in ("alpha", "beta", "alphabet")]
    spec = FilterSpec(fields={"name": TextFilter("name")})
    qs = Widget.objects.filter(company=company)
    ids = [str(mine[0].id), str(mine[1].id), str(mine[0].id)]  # a repeat is dropped
    assert bulk.resolve_selection({"ids": ids}, queryset=qs, spec=spec) == [mine[0].id, mine[1].id]
    found = bulk.resolve_selection({"filter": {"name": "alpha"}}, queryset=qs, spec=spec)
    assert set(found) == {mine[0].id, mine[2].id}
    for body in ({}, {"ids": []}, {"ids": ["x"], "filter": {}}, {"filter": {"name": "zzz"}}):
        with pytest.raises(ValidationFailed):
            bulk.resolve_selection(body, queryset=qs, spec=spec)
    with pytest.raises(ValidationFailed):
        bulk.resolve_selection({"ids": "not-a-list"}, queryset=qs, spec=spec)


def test_bad_and_foreign_ids_become_per_row_failures_never_a_500(
    hr_admin, company, other_company, ctx_for
):
    from core.filters import TextFilter

    mine = Widget.objects.create(company=company, name="mine")
    theirs = Widget.objects.create(company=other_company, name="theirs")
    spec = FilterSpec(fields={"name": TextFilter("name")})
    scoped = Widget.objects.filter(
        company=company
    )  # the caller's scope, as every selector builds it
    selection = bulk.resolve_selection(
        {"ids": [str(mine.id), "not-a-uuid", str(theirs.id), "1' OR '1'='1", "x" * 500, 7]},
        queryset=scoped,
        spec=spec,
    )
    seen = []

    def touch(item, ctx):
        seen.append(item)

    result = bulk.run_bulk(selection, touch, ctx_for(hr_admin, company), "tests.thing.closed")
    assert seen == [mine.id]  # another company's id never reaches the row function
    codes = [(r["ok"], r.get("code")) for r in result["results"]]
    assert codes == [
        (True, None),
        (False, "VALIDATION_ERROR"),
        (False, "NOT_FOUND"),
        (False, "VALIDATION_ERROR"),
        (False, "VALIDATION_ERROR"),
        (False, "VALIDATION_ERROR"),
    ]
    assert result["results"][2]["id"] == str(theirs.id)
    assert result["results"][4]["id"] == "x" * 64  # a hostile id is truncated, not echoed whole
    assert (result["succeeded"], result["failed"]) == (1, 5)
    assert "theirs" not in str(result) and Widget.objects.get(pk=theirs.pk).name == "theirs"


def test_other_company_id_is_indistinguishable_from_a_missing_one(company, other_company):
    theirs = Widget.objects.create(company=other_company, name="theirs")
    spec = FilterSpec()
    scoped = Widget.objects.filter(company=company)
    foreign, missing = bulk.resolve_selection(
        {"ids": [str(theirs.id), "00000000-0000-7000-8000-000000000000"]},
        queryset=scoped,
        spec=spec,
    )
    assert (
        (foreign.code, foreign.detail)
        == (missing.code, missing.detail)
        == ("NOT_FOUND", "We could not find this one.")
    )


def only_mine_permission(item, ctx):
    """Module level so a worker can import it: rows named 'deny-*' are not allowed."""
    return not Widget.objects.filter(pk=item, name__startswith="deny-").exists()


def rename_row(item, ctx):
    Widget.objects.filter(pk=item).update(notes="touched")


def test_async_bulk_reapplies_the_row_permission_in_the_worker(
    hr_admin, company, ctx_for, monkeypatch, on_commit
):
    monkeypatch.setattr(bulk, "ASYNC_THRESHOLD", 4)
    rows = [
        Widget.objects.create(company=company, name=f"{'deny' if i % 3 == 0 else 'ok'}-{i}")
        for i in range(9)
    ]
    spec = FilterSpec()
    selection = bulk.resolve_selection(
        {"ids": [str(r.id) for r in rows] + ["junk"]},
        queryset=Widget.objects.filter(company=company),
        spec=spec,
    )
    with on_commit():
        result = bulk.run_bulk(
            selection,
            rename_row,
            ctx_for(hr_admin, company),
            "tests.thing.closed",
            row_permission=only_mine_permission,
        )
    assert (
        result["jobRunId"]
        and result["failed"] == 1
        and result["results"][0]["code"] == "VALIDATION_ERROR"
    )
    run = JobRun.objects.get(pk=result["jobRunId"])
    assert run.state == "ok" and run.counts["row_permission"].endswith(":only_mine_permission")
    assert run.counts["succeeded"] == 6 and run.counts["failed"] == 4  # 3 denied + 1 junk id
    touched = set(Widget.objects.filter(notes="touched").values_list("name", flat=True))
    assert touched == {r.name for r in rows if r.name.startswith("ok-")}
    assert not Widget.objects.filter(name__startswith="deny-", notes="touched").exists()


def test_async_bulk_refuses_a_row_permission_it_cannot_import(
    hr_admin, company, ctx_for, monkeypatch
):
    monkeypatch.setattr(bulk, "ASYNC_THRESHOLD", 2)
    rows = [Widget.objects.create(company=company, name=f"w{i}") for i in range(4)]
    with pytest.raises(ValueError, match="row_permission"):
        bulk.run_bulk(
            [r.id for r in rows],
            rename_row,
            ctx_for(hr_admin, company),
            "x.y.z",
            row_permission=lambda i, c: True,
        )
    assert JobRun.objects.filter(name="core.bulk").count() == 0  # nothing was queued


def test_async_bulk_stops_if_access_was_removed_before_the_worker_ran(
    hr_admin, company, ctx_for, monkeypatch
):
    from apps.accounts.models import CompanyMembership
    from core.tasks import run_bulk_task

    monkeypatch.setattr(bulk, "ASYNC_THRESHOLD", 2)
    rows = [Widget.objects.create(company=company, name=f"w{i}") for i in range(4)]
    result = bulk.run_bulk([r.id for r in rows], rename_row, ctx_for(hr_admin, company), "x.y.z")
    CompanyMembership.objects.filter(user=hr_admin, company=company).update(status="inactive")
    run_bulk_task(job_run_id=result["jobRunId"])
    run = JobRun.objects.get(pk=result["jobRunId"])
    assert run.state == "failed" and run.error == "COMPANY_ACCESS_DENIED"
    assert not Widget.objects.filter(notes="touched").exists()
