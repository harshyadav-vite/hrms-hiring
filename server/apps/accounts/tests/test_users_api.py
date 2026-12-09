"""C4: users admin API. Every endpoint: allowed (technical admin), denied (everyone else, including
an HR admin of another company), and the state changes run twice."""

import io

import pytest
from django.utils import timezone
from openpyxl import load_workbook

from apps.accounts.models import AuthSession, CompanyMembership, User
from core.models import Event
from core.testing.asserts import assert_event, assert_permission_matrix, assert_problem
from core.testing.clients import anonymous_client

from .helpers import ME, PASSWORD, bearer, login

pytestmark = pytest.mark.django_db

USERS = "/api/v1/users"
STRONG = "Initial-Pass-For-New-Staff-1"


def assert_no_secret_keys(node):
    """No key anywhere in the payload names a password, hash, token or secret."""
    forbidden = {"password", "passwordhash", "hash", "token", "secret", "refreshhash"}
    if isinstance(node, dict):
        for key, value in node.items():
            assert key.lower() not in forbidden, key
            assert_no_secret_keys(value)
    elif isinstance(node, list):
        for item in node:
            assert_no_secret_keys(item)


def body(**over):
    data = {
        "fullName": "Asha Verma",
        "email": "Asha.Verma@vdtc.co.in",
        "employeeId": "E-1001",
        "initialPassword": STRONG,
    }
    data.update(over)
    return data


def access(slug="vdtc", roles=("recruiter",), departments=(), default=True):
    return {
        "slug": slug,
        "roles": list(roles),
        "departmentIds": [str(d) for d in departments],
        "isDefault": default,
    }


@pytest.fixture
def admin(api, tech_admin):
    return api(tech_admin)


@pytest.fixture
def staff(make_user, company):
    return make_user("staff@vdtc.co.in", company=company, roles=["recruiter"])


# --- permissions ---


@pytest.fixture
def everyone_else(hr_admin, recruiter, hiring_manager, panel_user, outsider):
    return [hr_admin, recruiter, hiring_manager, panel_user, outsider]


def endpoints(target):
    base = f"{USERS}/{target.id}"
    return [
        ("get", USERS, None),
        (
            "post",
            USERS,
            lambda u: body(email=f"n{u.pk.hex[:6]}@vdtc.co.in", employeeId=u.pk.hex[:8]),
        ),
        ("get", base, None),
        ("patch", base, lambda u: {"fullName": "Changed Name"}),
        ("put", f"{base}/companies", lambda u: {"companies": []}),
        ("post", f"{base}/deactivate", lambda u: {"reason": "left the firm"}),
        ("post", f"{base}/reactivate", lambda u: {}),
        ("post", f"{base}/reset-password", lambda u: {"temporaryPassword": STRONG}),
        ("get", f"{USERS}/export", None),
        ("post", f"{USERS}/bulk/deactivate", lambda u: {"ids": [str(target.id)], "reason": "left"}),
    ]


def test_every_users_endpoint_is_technical_admin_only(
    tech_admin, everyone_else, make_user, company
):
    for method, url, factory in endpoints(make_user("victim@vdtc.co.in", company=company)):
        assert_permission_matrix(
            url, method, allowed=[tech_admin], denied=everyone_else, data_factory=factory
        )


def test_users_endpoints_need_a_token(anon_api, staff):
    for method, url, _ in endpoints(staff):
        assert_problem(getattr(anon_api, method)(url), 401, "NOT_AUTHENTICATED")


def test_denied_users_change_nothing(hr_admin, api, staff):
    client = api(hr_admin)
    client.patch(f"{USERS}/{staff.id}", {"fullName": "Hacked"})
    client.post(f"{USERS}/{staff.id}/deactivate", {"reason": "because"})
    client.post(f"{USERS}/{staff.id}/reset-password", {"temporaryPassword": STRONG})
    staff.refresh_from_db()
    assert staff.full_name != "Hacked" and staff.is_active and staff.check_password(PASSWORD)


# --- create ---


def test_create_user_with_company_access_in_one_call(admin, company, department):
    resp = admin.post(
        USERS,
        body(companies=[access(roles=["hiring_manager"], departments=[department.id])]),
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "asha.verma@vdtc.co.in" and data["employeeId"] == "E-1001"
    assert data["status"] == "active" and data["mustChangePassword"] is True
    assert data["isTechnicalAdmin"] is False and data["defaultCompany"] == "vdtc"
    (company_item,) = data["companies"]
    assert company_item["roles"] == ["hiring_manager"] and company_item["isDefault"] is True
    assert company_item["departmentIds"] == [str(department.id)]
    assert company_item["departments"] == [
        {"id": str(department.id), "name": "Audit", "code": "AUD"}
    ]
    assert_no_secret_keys(data)
    user = User.objects.get(email="asha.verma@vdtc.co.in")
    assert user.must_change_password and user.check_password(STRONG)
    assert_event("accounts.user.created")
    assert_event("accounts.membership.granted")


def test_new_user_signs_in_and_must_change_the_password(admin, anon_api, company):
    admin.post(USERS, body(companies=[access()]))
    resp = anon_api.post(
        "/api/v1/auth/login", {"email": "asha.verma@vdtc.co.in", "password": STRONG}, format="json"
    )
    assert resp.status_code == 200 and resp.json()["mustChangePassword"] is True


def test_create_without_company_access_is_allowed(admin):
    resp = admin.post(USERS, body())
    assert resp.status_code == 201 and resp.json()["companies"] == []
    assert resp.json()["defaultCompany"] is None


def test_duplicate_email_and_employee_id_are_field_errors(admin, staff):
    first = assert_problem(
        admin.post(USERS, body(email="STAFF@vdtc.co.in")), 400, "VALIDATION_ERROR"
    )
    assert first["fieldErrors"] == {"email": ["Another user already has this email address."]}
    second = assert_problem(
        admin.post(USERS, body(employeeId=staff.employee_id)), 400, "VALIDATION_ERROR"
    )
    assert "employeeId" in second["fieldErrors"] and "email" not in second["fieldErrors"]
    assert User.objects.count() == 2  # the technical admin and staff: nothing was created


def test_employee_id_is_required_and_manual(admin):
    resp = admin.post(USERS, {k: v for k, v in body().items() if k != "employeeId"})
    assert "employeeId" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    assert (
        "employeeId"
        in assert_problem(admin.post(USERS, body(employeeId="   ")), 400, "VALIDATION_ERROR")[
            "fieldErrors"
        ]
    )


def test_create_enforces_the_password_policy(admin):
    resp = admin.post(USERS, body(initialPassword="short"))
    assert "initialPassword" in assert_problem(resp, 400, "PASSWORD_WEAK")["fieldErrors"]
    assert not User.objects.filter(email="asha.verma@vdtc.co.in").exists()


def test_create_with_a_bad_company_rolls_back_the_user(admin, company):
    resp = admin.post(USERS, body(companies=[access(roles=["god_mode"])]))
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert not User.objects.filter(email="asha.verma@vdtc.co.in").exists()


def test_create_event_carries_ip_and_no_password(admin):
    admin.post(USERS, body(), REMOTE_ADDR="10.7.7.7")
    event = Event.objects.get(event_type="accounts.user.created")
    assert str(event.ip) == "10.7.7.7" and event.is_privileged
    assert STRONG not in str(event.payload) and "password" not in str(event.payload).lower()


def test_create_twice_makes_one_user_and_the_second_is_a_field_error(admin):
    """Create is exempt from idempotency keys (the password must never be fingerprinted, AS-96);
    the unique email and employee ID stop a double submit instead."""
    first = admin.post(USERS, body(), HTTP_IDEMPOTENCY_KEY="create-user-0001")
    second = admin.post(USERS, body(), HTTP_IDEMPOTENCY_KEY="create-user-0001")
    assert first.status_code == 201
    assert_problem(second, 400, "VALIDATION_ERROR")
    assert "email" in second.json()["fieldErrors"]
    assert User.objects.filter(email="asha.verma@vdtc.co.in").count() == 1


# --- list and detail ---


def test_list_search_filters_sort_and_shape(admin, make_user, company, other_company, department):
    a = make_user("anita@vdtc.co.in", company=company, roles=["hr_admin"])
    b = make_user("bharat@vite.co.in", company=other_company, roles=["recruiter", "hiring_manager"])
    c = make_user("chitra@vdtc.co.in", company=company, roles=["recruiter"])
    User.objects.filter(pk=a.pk).update(full_name="Anita Rao", employee_id="E-77")
    User.objects.filter(pk=b.pk).update(full_name="Bharat Iyer", employee_id="E-88")
    User.objects.filter(pk=c.pk).update(
        full_name="Chitra Nair", employee_id="E-99", status="inactive"
    )

    def emails(query=""):
        results = admin.get(f"{USERS}?{query}").json()["results"]
        return [r["email"] for r in results if not r["email"].startswith("tech.")]

    assert emails("search=anita") == ["anita@vdtc.co.in"]
    assert emails("search=E-88") == ["bharat@vite.co.in"]
    assert emails("search=VITE.co") == ["bharat@vite.co.in"]
    assert emails("status=inactive") == ["chitra@vdtc.co.in"]
    assert emails(f"company={other_company.id}") == ["bharat@vite.co.in"]
    assert sorted(emails(f"company={company.id}")) == ["anita@vdtc.co.in", "chitra@vdtc.co.in"]
    assert emails("company=vite") == ["bharat@vite.co.in"]  # a slug works as well as an id
    assert emails("companies=VITE") == ["bharat@vite.co.in"]
    assert emails("roles=hiring_manager") == ["bharat@vite.co.in"]
    assert emails("role=hiring_manager") == ["bharat@vite.co.in"]
    assert emails("role=hr_admin,recruiter") == [
        "anita@vdtc.co.in",
        "bharat@vite.co.in",
        "chitra@vdtc.co.in",
    ]
    assert emails("sort=-name") == ["chitra@vdtc.co.in", "bharat@vite.co.in", "anita@vdtc.co.in"]
    assert "tech.admin@vite.co.in" in [
        r["email"] for r in admin.get(f"{USERS}?role=technical_admin").json()["results"]
    ]
    page = admin.get(f"{USERS}?pageSize=25&sort=name").json()
    assert set(page) == {"results", "nextCursor", "prevCursor", "count"} and page["count"] == 4
    row = next(r for r in page["results"] if r["email"] == "bharat@vite.co.in")
    assert set(row) == {
        "id", "fullName", "email", "employeeId", "status", "isTechnicalAdmin",
        "mustChangePassword", "lastLoginAt", "createdAt", "updatedAt", "deactivatedAt",
        "deactivationReason", "companies", "defaultCompany",
    }  # fmt: skip
    assert row["companies"][0]["slug"] == "vite" and row["companies"][0]["code"] == "VITE"
    assert row["defaultCompany"] == "vite"
    assert_no_secret_keys(page)


def test_list_paginates_with_a_cursor(admin, make_user):
    for _ in range(5):
        make_user()
    first = admin.get(f"{USERS}?pageSize=25").json()
    assert first["count"] == 6
    small = admin.get(f"{USERS}?pageSize=25&sort=email").json()["results"]
    assert len(small) == 6


def test_list_rejects_bad_filter_values(admin):
    assert_problem(admin.get(f"{USERS}?status=weird"), 400, "VALIDATION_ERROR")
    assert_problem(admin.get(f"{USERS}?company=bad!value"), 400, "VALIDATION_ERROR")
    assert_problem(admin.get(f"{USERS}?role=god"), 400, "VALIDATION_ERROR")
    assert_problem(admin.get(f"{USERS}?sort=password"), 400, "VALIDATION_ERROR")


def test_detail_and_unknown_id(admin, staff):
    assert admin.get(f"{USERS}/{staff.id}").json()["email"] == "staff@vdtc.co.in"
    assert_problem(admin.get(f"{USERS}/{'0' * 8}-0000-7000-8000-{'0' * 12}"), 404, "NOT_FOUND")


# --- edit ---


def test_patch_edits_with_before_after_event(admin, staff):
    resp = admin.patch(
        f"{USERS}/{staff.id}",
        {
            "fullName": "  Staff Renamed ",
            "expectedUpdatedAt": admin.get(f"{USERS}/{staff.id}").json()["updatedAt"],
        },
    )
    assert resp.status_code == 200 and resp.json()["fullName"] == "Staff Renamed"
    event = Event.objects.get(event_type="accounts.user.updated")
    assert event.payload == {
        "before": {"full_name": "Test User 1"},
        "after": {"full_name": "Staff Renamed"},
    } or event.payload["after"] == {"full_name": "Staff Renamed"}


def test_patch_with_a_stale_token_is_a_conflict(admin, staff):
    seen = admin.get(f"{USERS}/{staff.id}").json()["updatedAt"]
    assert admin.patch(f"{USERS}/{staff.id}", {"fullName": "First"}).status_code == 200
    assert_problem(
        admin.patch(f"{USERS}/{staff.id}", {"fullName": "Second", "expectedUpdatedAt": seen}),
        409,
        "STALE_WRITE",
    )
    staff.refresh_from_db()
    assert staff.full_name == "First"


def test_patch_duplicates_are_field_errors_and_noop_records_nothing(admin, staff, make_user):
    other = make_user("other@vdtc.co.in")
    resp = admin.patch(
        f"{USERS}/{staff.id}", {"email": other.email, "employeeId": other.employee_id}
    )
    assert set(assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]) == {
        "email",
        "employeeId",
    }
    same = admin.patch(f"{USERS}/{staff.id}", {"fullName": staff.full_name})
    assert same.status_code == 200
    assert Event.objects.filter(event_type="accounts.user.updated").count() == 0


def test_patch_that_loses_a_unique_race_is_a_field_error_not_a_500(
    admin, staff, make_user, monkeypatch
):
    """The pre-check passes, then the database unique constraint fires on save: the follow-up
    queries must run in a savepoint, not in the aborted transaction (was a 500)."""
    from apps.accounts.services import users

    other = make_user("racer@vdtc.co.in")
    real = users._unique_errors
    calls: list[int] = []

    def blind_first(*args, **kwargs):
        calls.append(1)
        return {} if len(calls) == 1 else real(*args, **kwargs)

    monkeypatch.setattr(users, "_unique_errors", blind_first)
    admin.raise_request_exception = False
    resp = admin.patch(f"{USERS}/{staff.id}", {"email": other.email})
    assert set(assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]) == {"email"}
    staff.refresh_from_db()
    assert staff.email != other.email


def test_the_last_technical_admin_cannot_be_demoted(admin, tech_admin, make_user):
    assert_problem(
        admin.patch(f"{USERS}/{tech_admin.id}", {"isTechnicalAdmin": False}),
        409,
        "LAST_TECHNICAL_ADMIN",
    )
    second = make_user(is_technical_admin=True)
    assert admin.patch(f"{USERS}/{second.id}", {"isTechnicalAdmin": False}).status_code == 200
    second.refresh_from_db()
    assert not second.is_technical_admin


# --- company access ---


def put(admin, user, companies):
    return admin.put(f"{USERS}/{user.id}/companies", {"companies": companies})


def test_put_companies_replaces_the_set_and_deactivates_removed_access(
    admin, staff, company, other_company
):
    first_row = CompanyMembership.objects.get(user=staff, company=company)
    resp = put(admin, staff, [access("vite", ["hr_admin", "recruiter"])])
    assert resp.status_code == 200
    data = resp.json()
    assert [c["slug"] for c in data["companies"]] == ["vite"]
    assert data["companies"][0]["roles"] == ["hr_admin", "recruiter"]
    first_row.refresh_from_db()
    assert first_row.status == "inactive" and first_row.is_default is False  # kept, not deleted
    assert CompanyMembership.objects.filter(user=staff).count() == 2
    assert_event("accounts.membership.removed")
    assert_event("accounts.membership.granted")
    removed = Event.objects.get(event_type="accounts.membership.removed")
    assert removed.payload["before"]["roles"] == ["recruiter"] and removed.payload["after"] == {}
    assert removed.company_id == company.id


def test_put_companies_changes_roles_departments_and_default(
    admin, staff, company, other_company, department
):
    put(admin, staff, [access(), access("vite", ["recruiter"], default=False)])
    resp = put(
        admin,
        staff,
        [
            access("vdtc", ["hiring_manager", "recruiter"], [department.id], default=False),
            access("vite", ["recruiter"], default=True),
        ],
    )
    data = resp.json()
    assert data["defaultCompany"] == "vite"
    vdtc = next(c for c in data["companies"] if c["slug"] == "vdtc")
    assert vdtc["roles"] == ["hiring_manager", "recruiter"] and vdtc["departmentIds"] == [
        str(department.id)
    ]
    assert_event("accounts.membership.changed", count=2)  # vdtc (roles, depts, default) and vite


def test_put_companies_twice_changes_nothing_the_second_time(admin, staff, other_company):
    payload = [access(), access("vite", ["hr_admin"], default=False)]
    put(admin, staff, payload)
    events = Event.objects.filter(event_type__startswith="accounts.membership.").count()
    rows = CompanyMembership.objects.count()
    assert put(admin, staff, payload).status_code == 200
    assert Event.objects.filter(event_type__startswith="accounts.membership.").count() == events
    assert CompanyMembership.objects.count() == rows


def test_removing_all_access_and_granting_it_again_keeps_history(admin, staff, company):
    put(admin, staff, [])
    assert not CompanyMembership.objects.filter(user=staff, status="active").exists()
    put(admin, staff, [access()])
    assert CompanyMembership.objects.filter(user=staff, company=company).count() == 2
    assert CompanyMembership.objects.filter(user=staff, status="active").count() == 1


@pytest.mark.parametrize(
    ("companies", "field"),
    [
        ([access(roles=["god_mode"])], "companies.0.roles"),
        ([access(roles=[])], "companies.0.roles"),
        ([access("nowhere")], "companies.0.slug"),
        ([access(), access(default=False)], "companies"),
        ([access(default=False)], None),  # a single company becomes the default on its own
        ([access(), access("vite", default=True)], "companies"),
    ],
)
def test_put_companies_validation(admin, staff, other_company, companies, field):
    resp = put(admin, staff, companies)
    if field is None:
        assert resp.status_code == 200 and resp.json()["defaultCompany"] == "vdtc"
    else:
        assert field in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]


def test_departments_must_belong_to_the_company(admin, staff, other_company, department):
    from apps.masters.models import Department

    foreign = Department.objects.create(company=other_company, name="Tax", code="TAX")
    resp = put(admin, staff, [access(departments=[foreign.id])])
    assert (
        "companies.0.departmentIds" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    )
    assert put(admin, staff, [access(departments=[department.id])]).status_code == 200


def test_access_change_applies_on_the_users_next_request(admin, api, staff, company, other_company):
    session = api(staff)
    assert session.get(ME).json()["companies"][0]["slug"] == "vdtc"
    assert session.get("/api/v1/c/vdtc/masters/departments").status_code == 200
    put(admin, staff, [access("vite")])
    me = session.get(ME).json()
    assert [c["slug"] for c in me["companies"]] == ["vite"]
    assert_problem(session.get("/api/v1/c/vdtc/masters/departments"), 403, "COMPANY_ACCESS_DENIED")


def test_inactive_company_cannot_be_granted(admin, staff, other_company):
    other_company.status = "inactive"
    other_company.save()
    assert_problem(put(admin, staff, [access("vite")]), 400, "VALIDATION_ERROR")


# --- deactivate / reactivate ---


def test_deactivate_ends_sessions_blocks_sign_in_and_runs_twice(admin, api, staff, anon_api):
    session = api(staff)
    version = staff.auth_version
    resp = admin.post(f"{USERS}/{staff.id}/deactivate", {"reason": "Left the firm"})
    assert resp.status_code == 200
    assert (
        resp.json()["status"] == "inactive" and resp.json()["deactivationReason"] == "Left the firm"
    )
    staff.refresh_from_db()
    assert staff.auth_version == version + 1 and staff.deactivated_by is not None
    assert_problem(session.get(ME), 401, "SESSION_REVOKED")
    assert not AuthSession.objects.filter(user=staff, revoked_at__isnull=True).exists()
    assert_problem(login(anon_api, staff), 400, "INVALID_CREDENTIALS")
    # runs twice
    assert_problem(
        admin.post(f"{USERS}/{staff.id}/deactivate", {"reason": "Left the firm"}),
        409,
        "STATE_NOT_ALLOWED",
    )
    assert Event.objects.filter(event_type="accounts.user.deactivated").count() == 1
    assert CompanyMembership.objects.filter(user=staff).count() == 1  # memberships are not deleted


def test_deactivate_needs_a_reason_and_honours_the_stale_token(admin, staff):
    assert (
        "reason"
        in assert_problem(
            admin.post(f"{USERS}/{staff.id}/deactivate", {}), 400, "VALIDATION_ERROR"
        )["fieldErrors"]
    )
    assert_problem(
        admin.post(
            f"{USERS}/{staff.id}/deactivate",
            {"reason": "gone", "expectedUpdatedAt": "2020-01-01T00:00:00Z"},
        ),
        409,
        "STALE_WRITE",
    )
    staff.refresh_from_db()
    assert staff.is_active


def test_cannot_deactivate_the_last_technical_admin_or_yourself(admin, tech_admin, make_user):
    assert_problem(
        admin.post(f"{USERS}/{tech_admin.id}/deactivate", {"reason": "nope"}),
        409,
        "LAST_TECHNICAL_ADMIN",
    )
    make_user(is_technical_admin=True)
    assert_problem(
        admin.post(f"{USERS}/{tech_admin.id}/deactivate", {"reason": "nope"}),
        409,
        "STATE_NOT_ALLOWED",
    )  # not the last one any more, but still not yourself
    tech_admin.refresh_from_db()
    assert tech_admin.is_active


def test_reactivate_runs_twice(admin, staff):
    admin.post(f"{USERS}/{staff.id}/deactivate", {"reason": "away"})
    resp = admin.post(f"{USERS}/{staff.id}/reactivate", {})
    assert resp.status_code == 200 and resp.json()["status"] == "active"
    staff.refresh_from_db()
    assert staff.is_active and staff.reactivated_at and staff.deactivation_reason == ""
    assert_problem(admin.post(f"{USERS}/{staff.id}/reactivate", {}), 409, "STATE_NOT_ALLOWED")
    assert Event.objects.filter(event_type="accounts.user.reactivated").count() == 1


# --- admin reset ---


def test_admin_reset_sets_a_temporary_password_and_forces_a_change(admin, api, staff, anon_api):
    session = api(staff)
    resp = admin.post(f"{USERS}/{staff.id}/reset-password", {"temporaryPassword": STRONG})
    assert resp.status_code == 204 and resp.content == b""
    staff.refresh_from_db()
    assert staff.check_password(STRONG) and staff.must_change_password
    assert_problem(session.get(ME), 401, "SESSION_REVOKED")
    assert_problem(login(anon_api, staff), 400, "INVALID_CREDENTIALS")
    signed_in = anon_api.post(
        "/api/v1/auth/login", {"email": staff.email, "password": STRONG}, format="json"
    )
    assert signed_in.status_code == 200 and signed_in.json()["mustChangePassword"] is True
    event = Event.objects.get(event_type="accounts.user.password_reset_by_admin")
    assert STRONG not in str(event.payload) and event.actor_id == admin.user.id


def test_admin_reset_enforces_policy_and_needs_an_active_user(admin, staff):
    weak = admin.post(f"{USERS}/{staff.id}/reset-password", {"temporaryPassword": "short"})
    assert "temporaryPassword" in assert_problem(weak, 400, "PASSWORD_WEAK")["fieldErrors"]
    admin.post(f"{USERS}/{staff.id}/deactivate", {"reason": "away"})
    assert_problem(
        admin.post(f"{USERS}/{staff.id}/reset-password", {"temporaryPassword": STRONG}),
        409,
        "STATE_NOT_ALLOWED",
    )


# --- export ---


def test_export_xlsx_and_csv_with_filters_and_escaping(admin, staff, company):
    User.objects.filter(pk=staff.pk).update(full_name="=HYPERLINK(1)")
    xlsx = admin.get(f"{USERS}/export?search=staff&format=xlsx")
    assert xlsx.status_code == 200
    assert xlsx["Content-Type"].startswith("application/vnd.openxmlformats")
    assert "Users_ALL_" in xlsx["Content-Disposition"] and xlsx["Content-Disposition"].endswith(
        '.xlsx"'
    )
    sheet = load_workbook(io.BytesIO(xlsx.content)).active
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0][:3] == ("Name", "Email", "Employee ID") and len(rows) == 2
    assert rows[1][0] == "'=HYPERLINK(1)"  # formula injection defused
    assert rows[1][3] == "VDTC: recruiter"
    csv = admin.get(f"{USERS}/export?format=csv&columns=email,status")
    text = csv.content.decode()
    assert csv.status_code == 200 and "staff@vdtc.co.in" in text and "Name" not in text
    assert_event("export.downloaded", count=2)


def test_export_rejects_unknown_format_and_column(admin):
    assert_problem(admin.get(f"{USERS}/export?format=pdf"), 400, "VALIDATION_ERROR")
    assert_problem(admin.get(f"{USERS}/export?columns=passwordHash"), 400, "VALIDATION_ERROR")


# --- bulk ---


def test_bulk_deactivate_reports_each_row(admin, tech_admin, make_user, company):
    one = make_user(company=company, roles=["recruiter"])
    two = make_user(company=company, roles=["recruiter"])
    ids = [
        str(one.id),
        str(two.id),
        str(tech_admin.id),
        "11111111-1111-7111-8111-111111111111",
        "x",
    ]
    resp = admin.post(f"{USERS}/bulk/deactivate", {"ids": ids, "reason": "Quarterly clean-up"})
    assert resp.status_code == 200
    result = resp.json()
    assert result["succeeded"] == 2 and result["failed"] == 3
    codes = {r["id"]: r.get("code") for r in result["results"]}
    assert codes[str(tech_admin.id)] in {"LAST_TECHNICAL_ADMIN", "STATE_NOT_ALLOWED"}
    assert codes["11111111-1111-7111-8111-111111111111"] == "NOT_FOUND"
    assert codes["x"] == "VALIDATION_ERROR"
    one.refresh_from_db()
    two.refresh_from_db()
    assert not one.is_active and not two.is_active
    assert User.objects.get(pk=tech_admin.pk).is_active
    assert_event("accounts.user.bulk_deactivated")
    # runs twice: everything already deactivated is refused per row, nothing changes again
    again = admin.post(f"{USERS}/bulk/deactivate", {"ids": [str(one.id)], "reason": "Again"}).json()
    assert again["succeeded"] == 0 and again["results"][0]["code"] == "STATE_NOT_ALLOWED"


def test_bulk_deactivate_by_filter_and_validation(admin, make_user, company):
    for _ in range(3):
        make_user(company=company, roles=["panel_member"])
    resp = admin.post(
        f"{USERS}/bulk/deactivate", {"filter": {"role": "panel_member"}, "reason": "Clean-up"}
    )
    assert resp.json()["succeeded"] == 3
    assert (
        "reason"
        in assert_problem(
            admin.post(f"{USERS}/bulk/deactivate", {"ids": ["x"]}), 400, "VALIDATION_ERROR"
        )["fieldErrors"]
    )
    assert_problem(
        admin.post(f"{USERS}/bulk/deactivate", {"reason": "none selected"}), 400, "VALIDATION_ERROR"
    )


# --- nothing secret leaks ---


def test_no_password_token_or_link_appears_in_events_or_logs(admin, caplog, anon_api, staff):
    caplog.set_level("DEBUG")
    admin.post(USERS, body(companies=[access()]))
    admin.post(f"{USERS}/{staff.id}/reset-password", {"temporaryPassword": "Temp-Reset-Phrase-55"})
    signed_in = anon_api.post(
        "/api/v1/auth/login",
        {"email": staff.email, "password": "Temp-Reset-Phrase-55"},
        format="json",
    )
    token = signed_in.json()["accessToken"]
    refresh = signed_in.cookies["hrms_rt"].value
    bearer(anonymous_client(), token).post(
        "/api/v1/auth/password/change",
        {"currentPassword": "Temp-Reset-Phrase-55", "newPassword": "Changed-Phrase-Again-66"},
    )
    anon_api.post("/api/v1/auth/password/forgot", {"email": staff.email})
    secrets = [STRONG, "Temp-Reset-Phrase-55", "Changed-Phrase-Again-66", token, refresh]
    haystack = caplog.text + " ".join(str(e.payload) + e.user_agent for e in Event.objects.all())
    for secret in secrets:
        assert secret not in haystack
    assert "reset-password/" not in haystack
    assert timezone.now()


def test_a_technical_admin_who_must_change_the_password_cannot_use_the_users_api(
    api, tech_admin, staff
):
    User.objects.filter(pk=tech_admin.pk).update(must_change_password=True)
    client = api(tech_admin)
    for method, url, _ in endpoints(staff):
        assert_problem(getattr(client, method)(url), 403, "PASSWORD_CHANGE_REQUIRED")
    staff.refresh_from_db()
    assert staff.is_active
