"""C1 (U18): the sign-in session, end to end over HTTP.

login -> me -> refresh (cookie rotation) -> logout, token reuse, idle and absolute limits,
lockout per account and per IP, deactivation, no-company users, JSON-only auth endpoints,
the cookie Origin check, and the auth.* events with their IP.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from django.conf import settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from core.models import Event
from core.testing.fixtures import TEST_PASSWORD

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/me"
COOKIE = "hrms_rt"
T0 = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC)


def _login(client: APIClient, user, password: str = TEST_PASSWORD):
    return client.post(LOGIN, {"email": user.email, "password": password}, format="json")


def _bearer(client: APIClient, token: str) -> APIClient:
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def _cookie_value(client) -> str:
    return client.cookies[COOKIE].value


def _set_cookie(client, value: str) -> None:
    client.cookies[COOKIE] = value


# --- the happy path -------------------------------------------------------------------------


def test_login_me_refresh_logout_round_trip(anon_api, hr_admin, company):
    client = anon_api
    resp = _login(client, hr_admin)
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert set(body) >= {"accessToken", "accessExpiresAt", "mustChangePassword"}
    assert body["mustChangePassword"] is False

    cookie = resp.cookies[COOKIE]
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "Strict"
    assert cookie["path"] == "/api/v1/auth"

    me = _bearer(client, body["accessToken"]).get(ME)
    assert me.status_code == 200
    assert me.json()["user"]["email"] == hr_admin.email
    assert [c["slug"] for c in me.json()["companies"]] == [company.slug]

    first_cookie = _cookie_value(client)
    client.credentials()  # the access token is not sent again; the refresh cookie carries on
    refreshed = client.post(REFRESH, format="json")
    assert refreshed.status_code == 200, refreshed.content
    # Two tokens minted in the same second are identical (same claims, coarse clock): check shape only.
    assert refreshed.json()["accessToken"].count(".") == 2
    assert _cookie_value(client) != first_cookie, "refresh must rotate the cookie"

    out = _bearer(client, refreshed.json()["accessToken"]).post(LOGOUT, format="json")
    assert out.status_code == 204
    assert _bearer(client, refreshed.json()["accessToken"]).get(ME).status_code == 401


def test_logout_really_ends_the_family(anon_api, hr_admin):
    token = _login(anon_api, hr_admin).json()["accessToken"]
    old_cookie = _cookie_value(anon_api)
    _bearer(anon_api, token).post(LOGOUT, format="json")
    anon_api.credentials()
    _set_cookie(anon_api, old_cookie)  # a copied cookie used after sign-out
    again = anon_api.post(REFRESH, format="json")
    assert again.status_code == 401
    assert again.json()["code"] == "REFRESH_INVALID"


# --- token reuse ----------------------------------------------------------------------------


def test_reusing_a_rotated_refresh_token_revokes_the_whole_family(anon_api, hr_admin, settings):
    settings.REFRESH_GRACE_SECONDS = 0  # grace off: a replay is reuse at once (see test_refresh_grace)
    access = _login(anon_api, hr_admin).json()["accessToken"]
    old_cookie = _cookie_value(anon_api)
    rotated = anon_api.post(REFRESH, format="json")
    assert rotated.status_code == 200
    newest_cookie = _cookie_value(anon_api)

    _set_cookie(anon_api, old_cookie)  # the attacker replays the old token
    reused = anon_api.post(REFRESH, format="json")
    assert reused.status_code == 401
    assert reused.json()["code"] == "TOKEN_REUSED"

    _set_cookie(anon_api, newest_cookie)  # the legitimate newest token is dead too
    dead = anon_api.post(REFRESH, format="json")
    assert dead.status_code == 401
    assert dead.json()["code"] == "TOKEN_REUSED"

    anon_api.credentials()
    assert _bearer(anon_api, rotated.json()["accessToken"]).get(ME).status_code == 401
    assert _bearer(anon_api, access).get(ME).status_code == 401
    assert Event.objects.filter(event_type="auth.token_reused", actor=hr_admin).exists()


# --- idle and absolute limits ---------------------------------------------------------------


def test_idle_limit_ends_the_session(anon_api, hr_admin):
    with time_machine.travel(T0, tick=False):
        _login(anon_api, hr_admin)
    later = T0 + dt.timedelta(minutes=settings.SESSION_IDLE_MINUTES + 1)
    with time_machine.travel(later, tick=False):
        resp = anon_api.post(REFRESH, format="json")
    assert resp.status_code == 401
    assert resp.json()["code"] == "SESSION_IDLE"


def test_absolute_cap_wins_over_steady_activity(anon_api, hr_admin):
    cap = dt.timedelta(hours=settings.SESSION_MAX_HOURS)
    step = dt.timedelta(minutes=settings.SESSION_IDLE_MINUTES - 5)  # active, never idle
    with time_machine.travel(T0, tick=False):
        _login(anon_api, hr_admin)
    moment = T0
    last = None
    while True:
        moment += step
        with time_machine.travel(moment, tick=False):
            last = anon_api.post(REFRESH, format="json")
        if last.status_code != 200:
            break
        assert moment < T0 + cap + step, "the cap must not slide with activity"
    assert moment >= T0 + cap
    assert last.status_code == 401
    assert last.json()["code"] == "SESSION_EXPIRED"


# --- lockout --------------------------------------------------------------------------------


def test_five_failures_lock_the_account_for_fifteen_minutes(anon_api, hr_admin):
    with time_machine.travel(T0, tick=False):
        for _ in range(settings.LOGIN_MAX_FAILS):
            bad = _login(anon_api, hr_admin, password="wrong-password-123")
            assert bad.status_code == 400
            assert bad.json()["code"] == "INVALID_CREDENTIALS"
        locked = _login(anon_api, hr_admin)  # the right password is refused too
        assert locked.status_code == 429
        assert locked.json()["code"] == "LOGIN_LOCKED"
    after = T0 + dt.timedelta(minutes=settings.LOCKOUT_MINUTES + 1)
    with time_machine.travel(after, tick=False):
        assert _login(anon_api, hr_admin).status_code == 200


def test_the_ip_lock_refuses_other_accounts_too(anon_api, hr_admin, make_user, company):
    other = make_user(company=company, roles=["recruiter"])
    for n in range(settings.LOGIN_MAX_FAILS):
        _login(anon_api, hr_admin, password=f"wrong-{n}-password")
    resp = _login(anon_api, other)
    assert resp.status_code == 429
    assert resp.json()["code"] == "LOGIN_LOCKED"


def test_unknown_email_gets_the_same_answer_as_a_wrong_password(anon_api, hr_admin):
    wrong = _login(anon_api, hr_admin, password="wrong-password-123")
    ghost = User(email="nobody.u18@vdtc.co.in")
    unknown = _login(anon_api, ghost, password="wrong-password-123")
    assert wrong.status_code == unknown.status_code == 400
    a, b = wrong.json(), unknown.json()
    for key in ("code", "title", "detail", "fieldErrors"):
        assert a.get(key) == b.get(key), key


# --- deactivation, no company, flags --------------------------------------------------------


def test_deactivated_user_gets_401_on_the_next_request(anon_api, hr_admin):
    token = _login(anon_api, hr_admin).json()["accessToken"]
    User.objects.filter(pk=hr_admin.pk).update(status=User.STATUS_INACTIVE)
    resp = _bearer(anon_api, token).get(ME)
    assert resp.status_code == 401
    assert resp.json()["code"] == "SESSION_REVOKED"


def test_user_without_company_access_is_refused_after_the_password(anon_api, make_user):
    loner = make_user()
    resp = _login(anon_api, loner)
    assert resp.status_code == 403
    assert resp.json()["code"] == "NO_COMPANY_ACCESS"


# --- JSON only -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content_type", ["application/x-www-form-urlencoded", "multipart/form-data"]
)
def test_auth_endpoints_refuse_form_posts(anon_api, hr_admin, content_type):
    body = f"email={hr_admin.email}&password={TEST_PASSWORD}"
    resp = anon_api.post(LOGIN, body, content_type=content_type)
    assert resp.status_code == 415


# --- cookie origin check ---------------------------------------------------------------------


def test_refresh_from_a_foreign_origin_is_refused(settings, anon_api, hr_admin):
    settings.COOKIE_ORIGIN_CHECK = True
    _login(anon_api, hr_admin)
    resp = anon_api.post(REFRESH, format="json", HTTP_ORIGIN="https://evil.example")
    assert resp.status_code == 403
    assert resp.json()["code"] == "ORIGIN_NOT_ALLOWED"
    missing = anon_api.post(REFRESH, format="json")
    assert missing.status_code == 403
    assert missing.json()["code"] == "ORIGIN_NOT_ALLOWED"


def test_refresh_from_the_app_origin_is_allowed(settings, anon_api, hr_admin):
    settings.COOKIE_ORIGIN_CHECK = True
    _login(anon_api, hr_admin)
    resp = anon_api.post(REFRESH, format="json", HTTP_ORIGIN=settings.PUBLIC_URL.rstrip("/"))
    assert resp.status_code == 200


# --- events ----------------------------------------------------------------------------------


def test_auth_events_are_written_with_the_ip_and_no_secrets(anon_api, hr_admin):
    _login(anon_api, hr_admin, password="wrong-password-123")
    token = _login(anon_api, hr_admin).json()["accessToken"]
    anon_api.post(REFRESH, format="json")
    _bearer(anon_api, token).post(LOGOUT, format="json")

    for event_type in ("auth.login_failed", "auth.login", "auth.token_refreshed", "auth.logout"):
        assert Event.objects.filter(event_type=event_type).exists(), event_type
    for event in Event.objects.filter(event_type__startswith="auth."):
        assert event.ip == "127.0.0.1", event.event_type
        text = str(event.payload)
        for secret in (TEST_PASSWORD, "wrong-password", hr_admin.email, token):
            assert secret not in text, event.event_type
