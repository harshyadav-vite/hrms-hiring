"""C1 (U18): passwords over HTTP: forgot / reset (single use, 30-minute expiry), the forced change
at first sign-in, and the administrator's temporary password.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from core.models import Event
from core.testing.fixtures import TEST_PASSWORD

LOGIN = "/api/v1/auth/login"
FORGOT = "/api/v1/auth/password/forgot"
RESET = "/api/v1/auth/password/reset"
CHANGE = "/api/v1/auth/password/change"
ME = "/api/v1/me"
NEW_PASSWORD = "Fresh-Passphrase-2026"
T0 = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC)


@pytest.fixture
def reset_links(monkeypatch):
    """Capture the reset link the mailer would send (the mail body is not stored in plain)."""
    from apps.accounts.services import devices

    sent: list[dict] = []

    def capture(user, email_type, context, *, request=None):
        if email_type == "staff_password_reset":
            sent.append({"user": user, "link": context["reset_link"]})
        return True

    monkeypatch.setattr(devices, "send_staff_email", capture)
    return sent


def _token_from(link: str) -> str:
    return link.rsplit("/", 1)[-1]


def _login(client, user, password=TEST_PASSWORD):
    return client.post(LOGIN, {"email": user.email, "password": password}, format="json")


def _request_reset(client, email: str):
    return client.post(FORGOT, {"email": email}, format="json")


# --- forgot: the same answer for everyone ----------------------------------------------------


def test_forgot_answers_202_for_known_and_unknown_emails(anon_api, hr_admin, reset_links):
    known = _request_reset(anon_api, hr_admin.email)
    unknown = _request_reset(anon_api, "nobody.u18@vdtc.co.in")
    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content == b""
    assert len(reset_links) == 1, "only the real account gets a mail"
    assert reset_links[0]["user"].pk == hr_admin.pk


def test_forgot_is_refused_for_a_form_post(anon_api):
    resp = anon_api.post(FORGOT, "email=x%40y.z", content_type="application/x-www-form-urlencoded")
    assert resp.status_code == 415


# --- reset: single use -----------------------------------------------------------------------


def test_reset_link_works_once_and_ends_every_session(anon_api, hr_admin, reset_links):
    token = _login(anon_api, hr_admin).json()["accessToken"]
    _request_reset(anon_api, hr_admin.email)
    link = _token_from(reset_links[-1]["link"])

    done = anon_api.post(RESET, {"token": link, "newPassword": NEW_PASSWORD}, format="json")
    assert done.status_code == 204

    again = anon_api.post(RESET, {"token": link, "newPassword": NEW_PASSWORD}, format="json")
    assert again.status_code == 400
    assert again.json()["code"] == "RESET_TOKEN_INVALID"

    anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert anon_api.get(ME).status_code == 401, "a reset ends the old sessions"
    anon_api.credentials()
    assert _login(anon_api, hr_admin, TEST_PASSWORD).status_code == 400
    assert _login(anon_api, hr_admin, NEW_PASSWORD).status_code == 200
    assert Event.objects.filter(event_type="auth.password_reset", actor=hr_admin).exists()


def test_a_newer_link_replaces_the_older_one(anon_api, hr_admin, reset_links):
    _request_reset(anon_api, hr_admin.email)
    _request_reset(anon_api, hr_admin.email)
    first, second = (_token_from(item["link"]) for item in reset_links[-2:])
    old = anon_api.post(RESET, {"token": first, "newPassword": NEW_PASSWORD}, format="json")
    assert old.status_code == 400
    assert old.json()["code"] == "RESET_TOKEN_INVALID"
    new = anon_api.post(RESET, {"token": second, "newPassword": NEW_PASSWORD}, format="json")
    assert new.status_code == 204


def test_a_weak_password_does_not_use_the_link_up(anon_api, hr_admin, reset_links):
    _request_reset(anon_api, hr_admin.email)
    link = _token_from(reset_links[-1]["link"])
    weak = anon_api.post(RESET, {"token": link, "newPassword": "short"}, format="json")
    assert weak.status_code == 400
    assert weak.json()["code"] == "PASSWORD_WEAK"
    good = anon_api.post(RESET, {"token": link, "newPassword": NEW_PASSWORD}, format="json")
    assert good.status_code == 204


def test_a_reset_link_expires_after_thirty_minutes(anon_api, hr_admin, reset_links):
    with time_machine.travel(T0, tick=False):
        _request_reset(anon_api, hr_admin.email)
    link = _token_from(reset_links[-1]["link"])
    with time_machine.travel(T0 + dt.timedelta(minutes=31), tick=False):
        late = anon_api.post(RESET, {"token": link, "newPassword": NEW_PASSWORD}, format="json")
    assert late.status_code == 400
    assert late.json()["code"] == "RESET_TOKEN_INVALID"


def test_a_random_token_is_refused(anon_api):
    resp = anon_api.post(
        RESET, {"token": "not-a-real-token", "newPassword": NEW_PASSWORD}, format="json"
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "RESET_TOKEN_INVALID"


def test_reset_is_refused_for_a_form_post(anon_api):
    resp = anon_api.post(
        RESET, "token=x&newPassword=y", content_type="application/x-www-form-urlencoded"
    )
    assert resp.status_code == 415


def test_reset_events_never_hold_the_password_or_the_link(anon_api, hr_admin, reset_links):
    _request_reset(anon_api, hr_admin.email)
    link = _token_from(reset_links[-1]["link"])
    anon_api.post(RESET, {"token": link, "newPassword": NEW_PASSWORD}, format="json")
    for event in Event.objects.filter(event_type__startswith="auth.password"):
        text = str(event.payload)
        assert NEW_PASSWORD not in text
        assert link not in text
        assert "reset-password" not in text


# --- forced change at first sign-in ----------------------------------------------------------


def test_a_user_who_must_change_password_is_gated_until_they_do(anon_api, hr_admin, company):
    from apps.accounts.models import User

    User.objects.filter(pk=hr_admin.pk).update(must_change_password=True)
    body = _login(anon_api, hr_admin).json()
    assert body["mustChangePassword"] is True
    token = body["accessToken"]
    anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    me = anon_api.get(ME)
    assert me.status_code == 200
    assert me.json()["user"]["mustChangePassword"] is True

    gated = anon_api.get(f"/api/v1/c/{company.slug}/masters/departments")
    assert gated.status_code == 403
    assert gated.json()["code"] == "PASSWORD_CHANGE_REQUIRED"

    wrong = anon_api.post(
        CHANGE, {"currentPassword": "not-it-123456", "newPassword": NEW_PASSWORD}, format="json"
    )
    assert wrong.status_code == 400
    assert wrong.json()["code"] == "PASSWORD_WRONG"

    changed = anon_api.post(
        CHANGE, {"currentPassword": TEST_PASSWORD, "newPassword": NEW_PASSWORD}, format="json"
    )
    assert changed.status_code == 200, changed.content
    assert changed.json()["mustChangePassword"] is False
    anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {changed.json()['accessToken']}")
    assert anon_api.get(f"/api/v1/c/{company.slug}/masters/departments").status_code == 200
    User.objects.filter(pk=hr_admin.pk).update(must_change_password=False)


def test_password_change_refuses_a_weak_new_password(anon_api, hr_admin):
    token = _login(anon_api, hr_admin).json()["accessToken"]
    anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    resp = anon_api.post(
        CHANGE, {"currentPassword": TEST_PASSWORD, "newPassword": "password1234"}, format="json"
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "PASSWORD_WEAK"


# --- sessions end with a password change or an administrator's reset ----------------------


def test_a_password_change_ends_the_other_sessions_but_not_this_one(anon_api, hr_admin, company):
    """Signing in twice gives two sessions. Changing the password in one ends the other."""
    first = _login(anon_api, hr_admin).json()["accessToken"]
    second_client = type(anon_api)()
    second = _login(second_client, hr_admin).json()["accessToken"]

    anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {first}")
    changed = anon_api.post(
        CHANGE, {"currentPassword": TEST_PASSWORD, "newPassword": NEW_PASSWORD}, format="json"
    )
    assert changed.status_code == 200, changed.content
    assert anon_api.get(ME).status_code == 200, "this session continues"

    second_client.credentials(HTTP_AUTHORIZATION=f"Bearer {second}")
    gone = second_client.get(ME)
    assert gone.status_code == 401, "the other session is ended"
    assert Event.objects.filter(event_type="auth.password_changed", actor=hr_admin).exists()


def test_an_administrator_reset_ends_sessions_and_forces_a_change(
    api, anon_api, tech_admin, hr_admin
):
    token = _login(anon_api, hr_admin).json()["accessToken"]
    temporary = "Temp-Passphrase-2026"
    reset = api(tech_admin).post(
        f"/api/v1/users/{hr_admin.pk}/reset-password",
        {"temporaryPassword": temporary},
        format="json",
    )
    assert reset.status_code in (200, 204), reset.content
    assert temporary.encode() not in reset.content, "the answer never carries the password"

    anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert anon_api.get(ME).status_code == 401, "the old sessions are over"
    anon_api.credentials()

    body = _login(anon_api, hr_admin, temporary).json()
    assert body["mustChangePassword"] is True
    for event in Event.objects.filter(event_type__contains="password"):
        assert temporary not in str(event.payload)
