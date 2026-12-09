"""C1: login, refresh, logout, /me."""

import datetime as dt

import pytest
import time_machine
from django.utils import timezone

from apps.accounts.models import AuthSession, CompanyMembership
from core.crypto import token_hash
from core.models import Event
from core.permissions import registry
from core.testing.asserts import assert_event, assert_problem
from core.testing.clients import anonymous_client

from .helpers import LOGIN, LOGOUT, ME, REFRESH, bearer, login

pytestmark = pytest.mark.django_db


def test_login_returns_token_pair_and_httponly_cookie(anon_api, hr_admin):
    resp = login(anon_api, hr_admin)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"accessToken", "accessExpiresAt", "mustChangePassword"}
    assert body["mustChangePassword"] is False
    cookie = resp.cookies["hrms_rt"]
    assert cookie["httponly"] and cookie["samesite"] == "Strict"
    assert cookie["path"] == "/api/v1/auth" and not cookie["secure"]  # Secure only in prod
    assert resp["Cache-Control"] == "no-store"
    session = AuthSession.objects.get(user=hr_admin)
    assert session.refresh_hash == token_hash(cookie.value) and cookie.value not in str(body)
    assert session.absolute_expires_at - session.login_at == dt.timedelta(hours=12)
    hr_admin.refresh_from_db()
    assert hr_admin.last_login_at == session.login_at


def test_login_event_carries_ip_and_user_agent_but_no_secrets(anon_api, hr_admin):
    resp = login(anon_api, hr_admin, HTTP_USER_AGENT="Mozilla/5.0 Test", REMOTE_ADDR="10.1.2.3")
    event = Event.objects.get(event_type="auth.login")
    assert str(event.ip) == "10.1.2.3" and event.user_agent == "Mozilla/5.0 Test"
    assert event.actor_id == hr_admin.id
    assert "password" not in str(event.payload).lower()
    assert resp.cookies["hrms_rt"].value not in str(event.payload)
    assert resp.json()["accessToken"] not in str(event.payload)


def test_unknown_email_and_wrong_password_look_identical(anon_api, hr_admin):
    wrong = login(anon_api, hr_admin, password="not-the-password")
    unknown = anon_api.post(
        LOGIN, {"email": "nobody@vdtc.co.in", "password": "x" * 14}, format="json"
    )
    a = assert_problem(wrong, 400, "INVALID_CREDENTIALS")
    b = assert_problem(unknown, 400, "INVALID_CREDENTIALS")
    assert a["detail"] == b["detail"] and a["title"] == b["title"]
    assert "hrms_rt" not in wrong.cookies and "hrms_rt" not in unknown.cookies
    assert_event("auth.login_failed", count=2)


def test_deactivated_user_cannot_sign_in(anon_api, hr_admin):
    hr_admin.status = "inactive"
    hr_admin.save()
    assert_problem(login(anon_api, hr_admin), 400, "INVALID_CREDENTIALS")


def test_email_is_case_insensitive(anon_api, hr_admin):
    resp = anon_api.post(
        LOGIN,
        {"email": f"  {hr_admin.email.upper()} ", "password": "Test-Password-123!"},
        format="json",
    )
    assert resp.status_code == 200


def test_missing_fields_are_a_validation_error(anon_api):
    resp = anon_api.post(LOGIN, {"email": "a@b.co"}, format="json")
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_user_without_company_access_gets_the_plan_sentence(anon_api, make_user):
    user = make_user()
    body = assert_problem(login(anon_api, user), 403, "NO_COMPANY_ACCESS")
    assert body["detail"] == "Your account has no company access yet. Contact the administrator."
    assert not AuthSession.objects.filter(user=user).exists()


def test_user_whose_only_membership_was_deactivated_gets_no_access(anon_api, hr_admin):
    CompanyMembership.objects.filter(user=hr_admin).update(status="inactive", is_default=False)
    assert_problem(login(anon_api, hr_admin), 403, "NO_COMPANY_ACCESS")


def test_technical_admin_without_membership_can_sign_in(anon_api, tech_admin):
    assert login(anon_api, tech_admin).status_code == 200


# --- refresh ---


def test_refresh_rotates_the_cookie_and_keeps_the_absolute_cap(anon_api, hr_admin):
    first = login(anon_api, hr_admin)
    old = first.cookies["hrms_rt"].value
    session = AuthSession.objects.get(user=hr_admin)
    cap = session.absolute_expires_at
    resp = anon_api.post(REFRESH)
    assert resp.status_code == 200 and resp.json()["accessToken"]
    new = resp.cookies["hrms_rt"].value
    assert new != old
    session.refresh_from_db()
    assert session.refresh_hash == token_hash(new) and token_hash(old) in session.rotated_hashes
    assert session.absolute_expires_at == cap  # does not slide
    assert_event("auth.token_refreshed")


def test_refresh_token_reuse_revokes_the_family_runs_twice(anon_api, hr_admin, settings):
    settings.REFRESH_GRACE_SECONDS = 0  # grace off: a replay is reuse at once (grace: test_refresh_grace.py)
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    fresh = anon_api.post(REFRESH).cookies["hrms_rt"].value  # first use: fine
    thief = anonymous_client()
    thief.cookies["hrms_rt"] = old
    assert_problem(thief.post(REFRESH), 401, "TOKEN_REUSED")  # second use of the same cookie
    assert AuthSession.objects.get(user=hr_admin).revoked_at is not None
    assert_event("auth.token_reused")
    # the legitimate holder of the newest token is out as well
    legit = anonymous_client()
    legit.cookies["hrms_rt"] = fresh
    assert_problem(legit.post(REFRESH), 401, "TOKEN_REUSED")
    thief.cookies["hrms_rt"] = old  # the first refusal cleared the cookie; replay it again
    assert_problem(thief.post(REFRESH), 401, "TOKEN_REUSED")  # and again: still refused
    assert_event("auth.token_reused", count=1)  # one event for one theft


def test_refresh_without_or_with_unknown_cookie(anon_api):
    assert_problem(anon_api.post(REFRESH), 401, "REFRESH_INVALID")
    anon_api.cookies["hrms_rt"] = "x" * 43
    assert_problem(anon_api.post(REFRESH), 401, "REFRESH_INVALID")


def test_refresh_past_the_absolute_cap_is_session_expired(anon_api, hr_admin):
    start = timezone.now()
    with time_machine.travel(start, tick=False):
        login(anon_api, hr_admin)
    with time_machine.travel(start + dt.timedelta(hours=11, minutes=50), tick=False):
        AuthSession.objects.update(last_seen_at=timezone.now())  # the person kept working
        assert anon_api.post(REFRESH).status_code == 200  # still inside the cap
    with time_machine.travel(start + dt.timedelta(hours=12, minutes=1), tick=False):
        # recent activity keeps the idle rule happy, but the cap does not slide
        AuthSession.objects.update(last_seen_at=timezone.now())
        resp = anon_api.post(REFRESH)
    assert_problem(resp, 401, "SESSION_EXPIRED")
    assert resp.cookies["hrms_rt"].value == ""  # cookie cleared


def test_refresh_after_idle_limit_is_session_idle(anon_api, hr_admin):
    start = timezone.now()
    with time_machine.travel(start, tick=False):
        login(anon_api, hr_admin)
    with time_machine.travel(start + dt.timedelta(minutes=31), tick=False):
        assert_problem(anon_api.post(REFRESH), 401, "SESSION_IDLE")


def test_background_refresh_does_not_count_as_activity(anon_api, hr_admin):
    start = timezone.now()
    with time_machine.travel(start, tick=False):
        login(anon_api, hr_admin)
    with time_machine.travel(start + dt.timedelta(minutes=10), tick=False):
        assert anon_api.post(REFRESH, HTTP_X_HRMS_BACKGROUND="1").status_code == 200
    assert AuthSession.objects.get(user=hr_admin).last_seen_at == start


def test_refresh_refused_for_deactivated_user(anon_api, hr_admin):
    login(anon_api, hr_admin)
    hr_admin.status = "inactive"
    hr_admin.save()
    assert_problem(anon_api.post(REFRESH), 401, "SESSION_REVOKED")


def test_refresh_cookie_is_not_an_access_token(anon_api, hr_admin):
    raw = login(anon_api, hr_admin).cookies["hrms_rt"].value
    other = bearer(anonymous_client(), raw)
    assert other.get(ME).status_code == 401


# --- logout ---


def test_logout_revokes_the_family_clears_cookie_and_is_idempotent(anon_api, hr_admin):
    token = login(anon_api, hr_admin).json()["accessToken"]
    resp = anon_api.post(LOGOUT)
    assert resp.status_code == 204 and resp.cookies["hrms_rt"].value == ""
    session = AuthSession.objects.get(user=hr_admin)
    assert session.revoked_at is not None and session.revoke_reason == "logout"
    assert anon_api.post(LOGOUT).status_code == 204  # runs twice
    assert_event("auth.logout", count=1)
    client = bearer(anonymous_client(), token)
    assert_problem(client.get(ME), 401, "SESSION_EXPIRED")
    assert_problem(anon_api.post(REFRESH), 401, "REFRESH_INVALID")


def test_logout_without_a_cookie_is_204(anon_api):
    assert anon_api.post(LOGOUT).status_code == 204


# --- /me ---


def test_me_requires_a_token(anon_api):
    assert_problem(anon_api.get(ME), 401, "NOT_AUTHENTICATED")


@pytest.mark.parametrize("role", ["hr_admin", "recruiter", "hiring_manager", "panel_member"])
def test_me_permissions_match_the_registry(api, make_user, company, role):
    user = make_user(company=company, roles=[role])
    body = api(user).get(ME).json()
    (item,) = body["companies"]
    assert item["slug"] == "vdtc" and item["roles"] == [role]
    assert item["permissions"] == sorted(registry.ROLE_BUNDLES.get(role, frozenset()))
    assert body["defaultCompany"] == "vdtc"


def test_me_shape(api, hr_admin, company):
    body = api(hr_admin).get(ME).json()
    assert set(body) == {
        "user",
        "companies",
        "defaultCompany",
        "session",
        "pollSeconds",
        "environment",
        "version",
    }
    assert body["user"] == {
        "id": str(hr_admin.id),
        "email": hr_admin.email,
        "fullName": hr_admin.full_name,
        "employeeId": hr_admin.employee_id,
        "isTechnicalAdmin": False,
        "mustChangePassword": False,
    }
    session = body["session"]
    assert session["idleTimeoutSeconds"] == 1800 and session["idleWarningSeconds"] == 120
    assert session["accessExpiresAt"] and session["absoluteExpiresAt"]
    assert body["pollSeconds"] == 60
    item = body["companies"][0]
    assert item["code"] == "VDTC" and item["setupComplete"] is True
    assert {"primary", "accent", "headingFont", "bodyFont"} <= set(item["branding"])
    assert item["departmentIds"] == []


def test_me_lists_department_ids(api, make_user, company, department):
    user = make_user(company=company, roles=["hiring_manager"], departments=[department])
    assert api(user).get(ME).json()["companies"][0]["departmentIds"] == [str(department.id)]


def test_technical_admin_gets_every_active_company_and_every_key(
    api, tech_admin, company, other_company
):
    body = api(tech_admin).get(ME).json()
    assert {c["slug"] for c in body["companies"]} == {"vdtc", "vite"}
    for item in body["companies"]:
        assert item["roles"] == ["technical_admin"]
        assert item["permissions"] == sorted(registry.PERMISSION_KEYS)
    assert body["user"]["isTechnicalAdmin"] is True


def test_me_never_lists_a_company_the_user_does_not_belong_to(
    api, outsider, company, other_company
):
    assert [c["slug"] for c in api(outsider).get(ME).json()["companies"]] == ["vite"]


def test_removed_membership_disappears_from_me_at_once(api, hr_admin, company, other_company):
    CompanyMembership.objects.create(user=hr_admin, company=other_company, roles=["recruiter"])
    client = api(hr_admin)
    assert {c["slug"] for c in client.get(ME).json()["companies"]} == {"vdtc", "vite"}
    CompanyMembership.objects.filter(user=hr_admin, company=other_company).update(status="inactive")
    assert [c["slug"] for c in client.get(ME).json()["companies"]] == ["vdtc"]
    resp = client.get("/api/v1/c/vite/masters/departments")
    assert resp.status_code in (403, 404)


def test_inactive_company_is_not_listed(api, hr_admin, company):
    company.status = "inactive"
    company.save()
    assert api(hr_admin).get(ME).json()["companies"] == []
