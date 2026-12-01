"""C5 (server side): staff import (E11). Inserts only; duplicates skipped; no password involved."""

import pytest

from apps.accounts.models import CompanyMembership, User
from core.models import Event
from core.testing.asserts import assert_event, assert_problem

pytestmark = pytest.mark.django_db

BASE = "/api/v1/imports/users"


def row(**over):
    data = {
        "fullName": "Asha Verma",
        "email": "asha@vdtc.co.in",
        "employeeId": "E-2001",
        "companySlug": "VDTC",
        "roles": "recruiter; hiring_manager",
        "departmentCodes": "",
        "isDefault": "Yes",
    }
    data.update(over)
    return data


def run(client, rows):
    validated = client.post(f"{BASE}/validate", {"filename": "staff.xlsx", "rows": rows}).json()
    committed = client.post(
        f"{BASE}/commit",
        {"batchId": validated["batchId"], "rowIndexes": [r["index"] for r in validated["rows"]]},
    )
    return validated, committed


def test_schema_lists_the_columns_without_any_password_column(api, tech_admin, company):
    schema = api(tech_admin).get(f"{BASE}/schema").json()
    keys = [c["key"] for c in schema["columns"]]
    assert keys == [
        "fullName", "email", "employeeId", "companySlug", "roles", "departmentCodes", "isDefault",
    ]  # fmt: skip
    assert not any("password" in k.lower() for k in keys)
    company_column = next(c for c in schema["columns"] if c["key"] == "companySlug")
    assert company_column["choices"] == ["VDTC"]


def test_import_creates_users_with_access_and_an_unusable_password(
    api, tech_admin, company, department
):
    client = api(tech_admin)
    _, committed = run(
        client,
        [
            row(departmentCodes="aud"),
            row(email="b@vdtc.co.in", employeeId="E-2002", companySlug="", roles=""),
        ],
    )
    result = committed.json()
    assert result["created"] == 2 and result["failed"] == 0
    asha = User.objects.get(email="asha@vdtc.co.in")
    assert not asha.has_usable_password() and asha.must_change_password
    member = CompanyMembership.objects.get(user=asha)
    assert member.roles == ["hiring_manager", "recruiter"] and member.is_default
    assert list(member.departments.values_list("code", flat=True)) == ["AUD"]
    assert CompanyMembership.objects.filter(user__email="b@vdtc.co.in").count() == 0
    created = Event.objects.filter(event_type="accounts.user.created", subject_id=asha.pk).get()
    assert created.payload["import_batch_id"] and created.source == "import"
    assert "password" not in str(created.payload).lower()


def test_import_runs_twice_without_creating_anything_new(api, tech_admin, company):
    client = api(tech_admin)
    validated, first = run(client, [row()])
    assert first.json()["created"] == 1
    again = client.post(
        f"{BASE}/commit", {"batchId": validated["batchId"], "rowIndexes": [0]}
    ).json()
    assert again["created"] == 0 and again["rows"][0]["status"] == "created"
    revalidated = client.post(
        f"{BASE}/validate", {"filename": "staff.xlsx", "rows": [row()]}
    ).json()
    assert revalidated["rows"][0]["status"] in {"duplicate", "created"}
    assert User.objects.filter(email="asha@vdtc.co.in").count() == 1


def test_existing_email_or_employee_id_is_skipped_not_updated(api, tech_admin, make_user, company):
    existing = make_user("asha@vdtc.co.in", company=company, roles=["recruiter"])
    other = make_user("zed@vdtc.co.in")
    validated, committed = run(
        api(tech_admin),
        [
            row(fullName="Changed Name"),
            row(email="new@vdtc.co.in", employeeId=other.employee_id.lower()),
            row(email="fresh@vdtc.co.in", employeeId="E-3003"),
        ],
    )
    assert [r["status"] for r in validated["rows"]] == ["duplicate", "duplicate", "valid"]
    result = committed.json()
    assert result["created"] == 1 and result["skippedDuplicate"] == 2
    existing.refresh_from_db()
    assert existing.full_name != "Changed Name"


def test_two_rows_with_the_same_email_create_one_user(api, tech_admin, company):
    _, committed = run(api(tech_admin), [row(), row(employeeId="E-9999", companySlug="", roles="")])
    assert committed.json()["created"] == 1 and committed.json()["skippedDuplicate"] == 1


def test_bad_role_or_department_fails_that_row_only(api, tech_admin, company):
    _, committed = run(
        api(tech_admin),
        [
            row(roles="god_mode"),
            row(email="c@vdtc.co.in", employeeId="E-4", departmentCodes="NOPE"),
            row(email="d@vdtc.co.in", employeeId="E-5", companySlug="", roles="recruiter"),
            row(email="ok@vdtc.co.in", employeeId="E-6"),
        ],
    )
    result = committed.json()
    assert result["created"] == 1 and result["failed"] == 3
    errors = [r.get("errors") for r in result["rows"]]
    assert "roles" in errors[0] and "departmentCodes" in errors[1] and "companySlug" in errors[2]
    assert User.objects.filter(email__in=["asha@vdtc.co.in", "c@vdtc.co.in"]).count() == 0
    assert_event("accounts.user.created", count=1)


def test_validation_flags_missing_and_malformed_cells(api, tech_admin, company):
    validated = (
        api(tech_admin)
        .post(
            f"{BASE}/validate",
            {
                "filename": "x.xlsx",
                "rows": [row(email="not-an-email"), row(fullName="", employeeId="")],
            },
        )
        .json()
    )
    assert validated["rows"][0]["status"] == "invalid" and "email" in validated["rows"][0]["errors"]
    assert {"fullName", "employeeId"} <= set(validated["rows"][1]["errors"])


def test_only_the_technical_admin_may_import(api, hr_admin, recruiter, outsider):
    for user in (hr_admin, recruiter, outsider):
        client = api(user)
        assert_problem(client.get(f"{BASE}/schema"), 403, "FORBIDDEN")
        assert_problem(
            client.post(f"{BASE}/validate", {"filename": "x", "rows": [row()]}), 403, "FORBIDDEN"
        )
    assert not User.objects.filter(email="asha@vdtc.co.in").exists()


def test_imported_person_can_use_forgot_password_to_get_in(
    api, tech_admin, company, anon_api, mail_outbox
):
    run(api(tech_admin), [row()])
    anon_api.post("/api/v1/auth/password/forgot", {"email": "asha@vdtc.co.in"})
    assert len(mail_outbox.for_type("staff_password_reset")) == 1
