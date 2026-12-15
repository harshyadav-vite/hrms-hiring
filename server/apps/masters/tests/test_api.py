import io

import pytest
from django.core.management import call_command
from openpyxl import load_workbook

from apps.masters import selectors, services
from apps.masters.kinds import KINDS
from apps.masters.models import Department, EmploymentType, Location, RejectionReason
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
    assert_runs_twice,
)

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc/masters"
LABEL = {slug: kind.label_field for slug, kind in KINDS.items()}
REQUIRED_EXTRAS = {"reasons": {"category": "offer_decline"}, "signatories": {"title": "Director"}}


def body(kind, n=1):
    data = {LABEL[kind]: f"Thing {n}"}
    if KINDS[kind].has_code:
        data["code"] = f"T{n:02d}"
    data.update(REQUIRED_EXTRAS.get(kind, {}))
    return data


@pytest.fixture
def ctx(company, hr_admin, ctx_for):
    return ctx_for(hr_admin, company)


# --- permission matrix -----------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(KINDS))
def test_permission_matrix(kind, hr_admin, recruiter, hiring_manager, panel_user, outsider):
    url = f"{BASE}/{kind}"
    assert_permission_matrix(
        url, "get", allowed=[hr_admin, recruiter, hiring_manager, panel_user], denied=[outsider]
    )
    assert_permission_matrix(
        url,
        "post",
        allowed=[hr_admin],
        denied=[recruiter, hiring_manager, panel_user, outsider],
        data_factory=lambda u: body(kind),
    )
    assert_permission_matrix(
        f"{url}/export", "get", allowed=[hr_admin, recruiter], denied=[outsider]
    )
    assert_permission_matrix(
        f"{url}/bulk/deactivate",
        "post",
        allowed=[hr_admin],
        denied=[recruiter, panel_user],
        data_factory=lambda u: {"ids": [], "reason": "x"},
    )


@pytest.mark.parametrize("kind", list(KINDS))
def test_other_company_denied(kind, api, outsider, ctx):
    row = services.create(ctx, KINDS[kind], body(kind))
    client = api(outsider)
    assert_other_company_denied(client, "get", f"{BASE}/{kind}")
    assert_other_company_denied(client, "get", f"{BASE}/{kind}/{row.pk}")
    assert_other_company_denied(client, "patch", f"{BASE}/{kind}/{row.pk}", body(kind, 2))
    assert_other_company_denied(
        client, "post", f"{BASE}/{kind}/bulk/deactivate", {"ids": [str(row.pk)], "reason": "nope"}
    )


def test_other_company_ids_never_touched(api, hr_admin, other_company, ctx):
    foreign = Department.objects.create(company=other_company, name="Audit", code="AUD")
    resp = api(hr_admin).post(
        f"{BASE}/departments/bulk/deactivate",
        {"ids": [str(foreign.pk)], "reason": "try it"},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.json()["results"][0]["code"] == "NOT_FOUND"
    foreign.refresh_from_db()
    assert foreign.status == "active"
    patched = api(hr_admin).patch(
        f"{BASE}/departments/{foreign.pk}", {"name": "Hacked"}, format="json"
    )
    assert patched.status_code == 404


# --- create / list / edit ---------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(KINDS))
def test_create_list_and_events(kind, api, hr_admin, ctx):
    resp = api(hr_admin).post(f"{BASE}/{kind}", body(kind), format="json")
    assert resp.status_code == 201, resp.content
    row = resp.json()
    assert row["status"] == "active" and row["id"]
    assert_event(KINDS[kind].event("created"))
    event = Event.objects.get(event_type=KINDS[kind].event("created"))
    assert event.payload["after"][LABEL[kind]] == "Thing 1"
    assert event.actor_id == hr_admin.pk
    listed = api(hr_admin).get(f"{BASE}/{kind}").json()
    assert listed["count"] == 1 and listed["results"][0]["id"] == row["id"]


def test_code_is_uppercased_and_validated(api, hr_admin, ctx):
    ok = api(hr_admin).post(
        f"{BASE}/departments", {"name": "Audit", "code": " aud "}, format="json"
    )
    assert ok.json()["code"] == "AUD"
    for bad in ("A-B", "1AB", "A", "AUD AUD"):
        resp = api(hr_admin).post(f"{BASE}/departments", {"name": "X", "code": bad}, format="json")
        assert "code" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    resp = api(hr_admin).post(f"{BASE}/departments", {"name": "", "code": ""}, format="json")
    assert set(assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]) == {"name", "code"}


def test_duplicate_code_is_a_field_error(api, hr_admin, ctx):
    api(hr_admin).post(f"{BASE}/departments", {"name": "Audit", "code": "AUD"}, format="json")
    resp = api(hr_admin).post(
        f"{BASE}/departments", {"name": "Other", "code": "aud"}, format="json"
    )
    assert "code" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    assert Department.objects.count() == 1


def test_duplicate_names_for_other_kinds(api, hr_admin, ctx):
    api(hr_admin).post(f"{BASE}/locations", {"name": "Delhi", "code": "DEL"}, format="json")
    r1 = api(hr_admin).post(f"{BASE}/locations", {"name": "delhi"}, format="json")
    assert "name" in assert_problem(r1, 400, "VALIDATION_ERROR")["fieldErrors"]
    r2 = api(hr_admin).post(f"{BASE}/locations", {"name": "Noida", "code": "del"}, format="json")
    assert "code" in assert_problem(r2, 400, "VALIDATION_ERROR")["fieldErrors"]
    # a location code is optional: many rows may leave it blank
    assert api(hr_admin).post(f"{BASE}/locations", {"name": "A"}, format="json").status_code == 201
    assert api(hr_admin).post(f"{BASE}/locations", {"name": "B"}, format="json").status_code == 201
    api(hr_admin).post(f"{BASE}/rejection-reasons", {"label": "Overqualified"}, format="json")
    r3 = api(hr_admin).post(f"{BASE}/rejection-reasons", {"label": "OVERQUALIFIED"}, format="json")
    assert "label" in assert_problem(r3, 400, "VALIDATION_ERROR")["fieldErrors"]


def test_same_code_in_two_companies_is_fine(api, hr_admin, other_company, ctx):
    Department.objects.create(company=other_company, name="Audit", code="AUD")
    resp = api(hr_admin).post(
        f"{BASE}/departments", {"name": "Audit", "code": "AUD"}, format="json"
    )
    assert resp.status_code == 201


def test_patch_with_stale_write_and_event(api, hr_admin, ctx):
    created = (
        api(hr_admin)
        .post(f"{BASE}/departments", {"name": "Audit", "code": "AUD"}, format="json")
        .json()
    )
    url = f"{BASE}/departments/{created['id']}"
    ok = api(hr_admin).patch(
        url, {"name": "Audit & Assurance", "expectedUpdatedAt": created["updatedAt"]}, format="json"
    )
    assert ok.status_code == 200 and ok.json()["name"] == "Audit & Assurance"
    event = Event.objects.get(event_type="masters.department.updated")
    assert event.payload["before"] == {"name": "Audit"}
    assert event.payload["after"] == {"name": "Audit & Assurance"}
    stale = api(hr_admin).patch(
        url, {"name": "Again", "expectedUpdatedAt": created["updatedAt"]}, format="json"
    )
    assert_problem(stale, 409, "STALE_WRITE")
    assert Department.objects.get().name == "Audit & Assurance"


def test_blank_location_code_cannot_be_set_to_a_taken_code(api, hr_admin, ctx):
    Location.objects.create(company=ctx.company, name="Delhi", code="DEL")
    other = Location.objects.create(company=ctx.company, name="Noida")
    resp = api(hr_admin).patch(f"{BASE}/locations/{other.pk}", {"code": "del"}, format="json")
    assert "code" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]


def test_department_code_is_immutable(api, hr_admin, ctx):
    dept = Department.objects.create(company=ctx.company, name="Audit", code="AUD")
    url = f"{BASE}/departments/{dept.pk}"
    resp = api(hr_admin).patch(url, {"code": "AUDIT"}, format="json")
    assert "code" in assert_problem(resp, 400, "CODE_IMMUTABLE")["fieldErrors"]
    dept.refresh_from_db()
    assert dept.code == "AUD"
    assert_event("masters.department.updated", count=0)
    # sending the same code back (any case), or editing only the name, is fine
    ok = api(hr_admin).patch(url, {"name": "Audit and Assurance", "code": "aud"}, format="json")
    assert ok.status_code == 200 and ok.json()["code"] == "AUD"
    assert api(hr_admin).patch(url, {"name": "Audit team"}, format="json").status_code == 200


def test_location_code_can_be_set_once_then_is_locked(api, hr_admin, ctx):
    loc = Location.objects.create(company=ctx.company, name="Delhi")
    url = f"{BASE}/locations/{loc.pk}"
    assert api(hr_admin).patch(url, {"code": "del"}, format="json").json()["code"] == "DEL"
    resp = api(hr_admin).patch(url, {"code": "DLI"}, format="json")
    assert_problem(resp, 400, "CODE_IMMUTABLE")
    assert Location.objects.get().code == "DEL"


def test_list_search_filter_sort_and_isolation(api, hr_admin, other_company, ctx):
    Department.objects.create(company=other_company, name="Foreign", code="FOR")
    for name, code in (("Audit", "AUD"), ("Taxation", "TAX"), ("Advisory", "ADV")):
        Department.objects.create(company=ctx.company, name=name, code=code)
    Department.objects.filter(code="ADV").update(status="inactive")
    client = api(hr_admin)

    def names(qs):
        return [r["name"] for r in client.get(f"{BASE}/departments{qs}").json()["results"]]

    assert names("") == ["Advisory", "Audit", "Taxation"]
    assert names("?search=tax") == ["Taxation"]
    assert names("?search=AUD") == ["Audit"]
    assert names("?status=inactive") == ["Advisory"]
    assert names("?sort=-code") == ["Taxation", "Audit", "Advisory"]
    assert "Foreign" not in names("?pageSize=250")
    assert_problem(client.get(f"{BASE}/departments?sort=bogus"), 400, "VALIDATION_ERROR")
    assert client.get(f"{BASE}/departments?pageSize=25").json()["nextCursor"] is None


def test_unknown_kind_is_404(api, hr_admin, company):
    assert_problem(api(hr_admin).get(f"{BASE}/widgets"), 404, "NOT_FOUND")


# --- deactivate / activate ---------------------------------------------------------------------


def test_deactivate_twice_runs_twice(ctx, api, hr_admin):
    kind = KINDS["departments"]
    row = services.create(ctx, kind, {"name": "Audit", "code": "AUD"})
    assert_runs_twice(
        lambda: services.deactivate(ctx, kind, row.pk, "Merged into Tax"),
        code="STATE_NOT_ALLOWED",
        model=Department,
    )
    row.refresh_from_db()
    assert row.status == "inactive" and row.deactivation_reason == "Merged into Tax"
    assert row.deactivated_by == hr_admin and row.deactivated_at is not None
    assert_event("masters.department.deactivated", subject=row)
    resp = api(hr_admin).post(
        f"{BASE}/departments/{row.pk}/deactivate", {"reason": "again"}, format="json"
    )
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert_event("masters.department.deactivated", subject=row)  # still just one


def test_deactivate_needs_a_reason(api, hr_admin, ctx):
    row = Department.objects.create(company=ctx.company, name="Audit", code="AUD")
    resp = api(hr_admin).post(
        f"{BASE}/departments/{row.pk}/deactivate", {"reason": " "}, format="json"
    )
    assert "reason" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    resp = api(hr_admin).post(
        f"{BASE}/departments/bulk/deactivate", {"ids": [str(row.pk)]}, format="json"
    )
    assert "reason" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]


def test_bulk_deactivate_per_row_results_and_runs_twice(api, hr_admin, ctx):
    rows = [Location.objects.create(company=ctx.company, name=f"L{i}") for i in range(3)]
    ids = [str(r.pk) for r in rows]
    payload = {"ids": ids + ["not-a-uuid"], "reason": "Office closed"}
    first = api(hr_admin).post(f"{BASE}/locations/bulk/deactivate", payload, format="json").json()
    assert first["succeeded"] == 3 and first["failed"] == 1
    assert first["results"][-1]["code"] == "VALIDATION_ERROR"
    assert Location.objects.filter(status="inactive").count() == 3
    second = api(hr_admin).post(f"{BASE}/locations/bulk/deactivate", payload, format="json").json()
    assert second["succeeded"] == 0 and second["failed"] == 4
    assert {r["code"] for r in second["results"][:3]} == {"STATE_NOT_ALLOWED"}
    assert Event.objects.filter(event_type="masters.location.deactivated").count() == 3


def test_bulk_deactivate_by_filter_and_activate(api, hr_admin, ctx):
    for name in ("Aaa", "Abb", "Ccc"):
        RejectionReason.objects.create(company=ctx.company, label=name)
    resp = api(hr_admin).post(
        f"{BASE}/rejection-reasons/bulk/deactivate",
        {"filter": {"search": "A"}, "reason": "Retired"},
        format="json",
    )
    assert resp.json()["succeeded"] == 2
    assert RejectionReason.objects.filter(status="active").get().label == "Ccc"
    back = (
        api(hr_admin)
        .post(
            f"{BASE}/rejection-reasons/bulk/activate",
            {"filter": {"status": "inactive"}},
            format="json",
        )
        .json()
    )
    assert back["succeeded"] == 2
    assert RejectionReason.objects.filter(status="active").count() == 3
    row = RejectionReason.objects.get(label="Aaa")
    assert row.deactivation_reason == "" and row.deactivated_at is None


def test_deactivated_row_stays_referenced_and_leaves_pickers(ctx):
    kind = KINDS["departments"]
    keep = services.create(ctx, kind, {"name": "Audit", "code": "AUD"})
    gone = services.create(ctx, kind, {"name": "Tax", "code": "TAX"})
    services.deactivate(ctx, kind, gone.pk, "No longer used")
    assert list(selectors.active_departments(ctx.company)) == [keep]
    assert Department.objects.filter(pk=gone.pk).exists()


def test_inactive_code_cannot_be_reused(ctx):
    kind = KINDS["departments"]
    row = services.create(ctx, kind, {"name": "Audit", "code": "AUD"})
    services.deactivate(ctx, kind, row.pk, "Closed down")
    with pytest.raises(services.DuplicateMaster) as caught:
        services.create(ctx, kind, {"name": "New audit", "code": "AUD"})
    assert "inactive" in caught.value.field_errors["code"][0]


# --- seed ---------------------------------------------------------------------------------------


def test_seed_employment_types_runs_twice(company, other_company):
    call_command("seed_employment_types")
    call_command("seed_employment_types")
    expected = {"Full-time", "Part-time", "Contract", "Internship", "Articleship", "Trainee"}
    for c in (company, other_company):
        names = set(EmploymentType.objects.filter(company=c).values_list("name", flat=True))
        assert names == expected
        assert EmploymentType.objects.filter(company=c).count() == 6
    assert services.seed_employment_types(company) == 0


def test_seed_does_not_create_departments_or_locations(company):
    call_command("seed_employment_types")
    assert Department.objects.count() == 0 and Location.objects.count() == 0


# --- export -------------------------------------------------------------------------------------


def test_export_file_name_columns_and_filters(api, hr_admin, recruiter, ctx, freeze_ist):
    freeze_ist("30-11-2026 14:30")
    Department.objects.create(company=ctx.company, name="Audit", code="AUD")
    Department.objects.create(company=ctx.company, name="=cmd()", code="CMD")
    resp = api(recruiter).get(f"{BASE}/departments/export?sort=code")
    assert resp.status_code == 200
    assert (
        resp["Content-Disposition"]
        == 'attachment; filename="Departments_VDTC_30-11-2026_1430.xlsx"'
    )
    sheet = load_workbook(io.BytesIO(resp.content)).active
    assert [c.value for c in sheet[1]][:3] == ["Name", "Code", "Status"]
    assert [r[0].value for r in sheet.iter_rows(min_row=2)] == ["Audit", "'=cmd()"]
    searched = api(hr_admin).get(f"{BASE}/departments/export?search=aud")
    assert load_workbook(io.BytesIO(searched.content)).active.max_row == 2
    assert_event("export.downloaded", count=2)


def test_export_csv_for_rejection_reasons(api, hr_admin, ctx):
    RejectionReason.objects.create(company=ctx.company, label="Not a fit")
    resp = api(hr_admin).get(f"{BASE}/rejection-reasons/export?format=csv")
    text = resp.content.decode("utf-8-sig")
    assert resp["Content-Type"].startswith("text/csv")
    assert "Reason,Status" in text and "Not a fit" in text


# --- case-insensitive uniqueness is enforced by the database -----------------------------------


@pytest.mark.parametrize(
    ("model", "field"),
    [(Location, "name"), (EmploymentType, "name"), (RejectionReason, "label")],
)
def test_database_refuses_names_that_differ_only_in_case(model, field, ctx):
    from django.db import IntegrityError, transaction

    model.objects.create(company=ctx.company, **{field: "Same Thing"})
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.create(company=ctx.company, **{field: "SAME thing"})
    assert model.objects.count() == 1


def test_race_between_check_and_insert_is_a_field_error(ctx, monkeypatch):
    """Two people save "Delhi" at once: both pass the pre-check, the index stops the second."""
    kind = KINDS["locations"]
    services.create(ctx, kind, {"name": "Delhi"})
    monkeypatch.setattr(services, "_check_duplicates", lambda *a, **k: None)
    with pytest.raises(services.DuplicateMaster) as caught:
        services.create(ctx, kind, {"name": "DELHI"})
    assert "name" in caught.value.field_errors
    assert Location.objects.count() == 1


def test_database_refuses_lower_case_codes(ctx):
    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError), transaction.atomic():
        Department.objects.bulk_create([Department(company=ctx.company, name="X", code="low")])
