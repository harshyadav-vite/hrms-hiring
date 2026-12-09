"""BUG-U33-04: a refresh token rotated a moment ago is accepted once more (same successor).

Two refreshes with the same cookie (two tabs, StrictMode, a retry) must not look like theft. Reuse
detection stays: an older token, a second grace use, or a replay after the window revokes the family.
"""

import datetime as dt
import threading

import pytest
import time_machine
from django.db import connection

from apps.accounts.models import AuthSession
from apps.accounts.services import sessions
from core.crypto import token_hash
from core.models import Event
from core.testing.asserts import assert_event, assert_problem
from core.testing.clients import anonymous_client

from .helpers import LOGOUT, PASSWORD, REFRESH, bearer, login

pytestmark = pytest.mark.django_db

T0 = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC)


def _client_with(cookie: str):
    client = anonymous_client()
    client.cookies["hrms_rt"] = cookie
    return client


def _refresh(cookie: str, **extra):
    return _client_with(cookie).post(REFRESH, format="json", **extra)


def _me(access: str) -> int:
    return bearer(anonymous_client(), access).get("/api/v1/me").status_code


CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64) Chrome/120.0 Safari/537.36"
FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"


def _session(user) -> AuthSession:
    return AuthSession.objects.get(user=user)


def test_second_refresh_with_the_same_cookie_gets_the_same_successor(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    first = _refresh(old)
    second = _refresh(old)  # the duplicate, a moment later
    assert first.status_code == 200 and second.status_code == 200
    new = first.cookies["hrms_rt"].value
    assert second.cookies["hrms_rt"].value == new != old  # same successor, chain stays linear
    assert first.json()["accessToken"] and second.json()["accessToken"]
    session = _session(hr_admin)
    assert session.revoked_at is None
    assert session.refresh_hash == token_hash(new)
    assert session.rotated_hashes == [token_hash(old)]  # one rotation only, no second successor
    assert_event("auth.token_refreshed", count=1)
    assert_event("auth.refresh.grace_used", count=1)
    # the family is alive: the successor rotates normally and the access token works
    assert _refresh(new).status_code == 200


def test_grace_access_token_is_valid_for_the_same_session(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    _refresh(old)
    second = _refresh(old)
    api = anonymous_client()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {second.json()['accessToken']}")
    assert api.get("/api/v1/me").status_code == 200


def test_grace_can_be_used_only_once(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    first = _refresh(old)
    assert _refresh(old).status_code == 200  # grace spent
    assert_problem(_refresh(old), 401, "TOKEN_REUSED")  # a third presentation is reuse
    assert _session(hr_admin).revoked_at is not None
    assert_event("auth.token_reused", count=1)
    # and the successor of the first rotation died with the family
    assert_problem(_refresh(first.cookies["hrms_rt"].value), 401, "TOKEN_REUSED")


def test_replay_after_the_window_is_reuse(anon_api, hr_admin, settings):
    settings.REFRESH_GRACE_SECONDS = 20
    with time_machine.travel(T0, tick=False):
        old = login(anon_api, hr_admin).cookies["hrms_rt"].value
        assert _refresh(old).status_code == 200
    with time_machine.travel(T0 + dt.timedelta(seconds=21), tick=False):
        assert_problem(_refresh(old), 401, "TOKEN_REUSED")
    assert _session(hr_admin).revoked_at is not None
    assert_event("auth.refresh.grace_used", count=0)
    assert_event("auth.token_reused", count=1)


def test_replay_inside_the_window_is_accepted(anon_api, hr_admin, settings):
    settings.REFRESH_GRACE_SECONDS = 20
    with time_machine.travel(T0, tick=False):
        old = login(anon_api, hr_admin).cookies["hrms_rt"].value
        assert _refresh(old).status_code == 200
    with time_machine.travel(T0 + dt.timedelta(seconds=19), tick=False):
        assert _refresh(old).status_code == 200


def test_a_token_two_rotations_back_is_reuse(anon_api, hr_admin):
    oldest = login(anon_api, hr_admin).cookies["hrms_rt"].value
    middle = _refresh(oldest).cookies["hrms_rt"].value
    newest = _refresh(middle).cookies["hrms_rt"].value
    assert_problem(_refresh(oldest), 401, "TOKEN_REUSED")  # inside the window, but not the previous one
    assert _session(hr_admin).revoked_at is not None
    assert_event("auth.refresh.grace_used", count=0)
    assert_problem(_refresh(newest), 401, "TOKEN_REUSED")


def test_the_previous_token_after_the_chain_moved_on_is_reuse(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    new = _refresh(old).cookies["hrms_rt"].value
    assert _refresh(new).status_code == 200  # the legitimate client rotated again at once
    assert_problem(_refresh(old), 401, "TOKEN_REUSED")


def test_grace_off_means_reuse_at_once(anon_api, hr_admin, settings):
    settings.REFRESH_GRACE_SECONDS = 0
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    assert _refresh(old).status_code == 200
    assert_problem(_refresh(old), 401, "TOKEN_REUSED")


def test_grace_does_not_revive_a_revoked_or_deactivated_session(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    assert _refresh(old).status_code == 200
    hr_admin.status = "inactive"
    hr_admin.save()
    assert_problem(_refresh(old), 401, "SESSION_REVOKED")


def test_tokens_never_appear_in_events_or_the_database(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    first = _refresh(old)
    new = first.cookies["hrms_rt"].value
    second = _refresh(old)
    _refresh(old)  # reuse, family revoked
    blob = " ".join(str(e.payload) + str(e.actor_label) for e in Event.objects.all())
    for secret in (old, new, first.json()["accessToken"], second.json()["accessToken"]):
        assert secret not in blob
    session = _session(hr_admin)
    stored = f"{session.refresh_hash} {session.rotated_hashes} {session.revoke_reason}"
    assert old not in stored and new not in stored  # hashes only


@pytest.mark.django_db(transaction=True)
def test_concurrent_double_refresh_serialises_on_the_row_lock(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    barrier = threading.Barrier(2)
    results: list = []

    def worker():
        try:
            barrier.wait(timeout=10)
            results.append(_refresh(old))
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert len(results) == 2
    assert [r.status_code for r in results] == [200, 200]
    assert results[0].cookies["hrms_rt"].value == results[1].cookies["hrms_rt"].value
    session = _session(hr_admin)
    assert session.revoked_at is None
    assert session.rotated_hashes == [token_hash(old)]
    assert_event("auth.token_refreshed", count=1)
    assert_event("auth.refresh.grace_used", count=1)


# --- review follow-ups (default grace window throughout) ---


def test_grace_successor_is_encrypted_and_cleared_when_spent_or_replaced(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    new = _refresh(old).cookies["hrms_rt"].value
    with connection.cursor() as cur:
        cur.execute("SELECT grace_successor FROM accounts_authsession")
        (stored,) = cur.fetchone()
    assert stored is not None and new.encode() not in bytes(stored)  # encrypted at rest
    assert _session(hr_admin).grace_successor == new
    assert _refresh(old).status_code == 200  # grace use
    assert _session(hr_admin).grace_successor is None
    newest = _refresh(new).cookies["hrms_rt"].value  # next rotation stores a fresh one
    assert _session(hr_admin).grace_successor == newest != new


def test_successors_are_independent_random_tokens(anon_api, hr_admin):
    a = login(anon_api, hr_admin).cookies["hrms_rt"].value
    b = _refresh(a).cookies["hrms_rt"].value
    c = _refresh(b).cookies["hrms_rt"].value
    assert len({a, b, c}) == 3
    assert not hasattr(sessions, "next_refresh_token")


def test_access_tokens_die_after_a_reuse_revocation(anon_api, hr_admin):
    first = login(anon_api, hr_admin)
    old = first.cookies["hrms_rt"].value
    access_1 = first.json()["accessToken"]
    second = _refresh(old)
    access_2 = second.json()["accessToken"]
    assert _me(access_1) == 200 and _me(access_2) == 200
    assert _refresh(old).status_code == 200  # grace
    assert_problem(_refresh(old), 401, "TOKEN_REUSED")  # third use: reuse
    assert _me(access_1) == 401 and _me(access_2) == 401


def test_replay_after_revocation_stays_refused_with_one_reuse_event(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    new = _refresh(old).cookies["hrms_rt"].value
    assert _refresh(old).status_code == 200
    for _ in range(3):
        assert_problem(_refresh(old), 401, "TOKEN_REUSED")
    assert_problem(_refresh(new), 401, "TOKEN_REUSED")
    assert_event("auth.token_reused", count=1)
    assert_event("auth.refresh.grace_used", count=1)


def test_grace_is_dead_after_logout(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    new = _refresh(old).cookies["hrms_rt"].value
    assert _client_with(new).post(LOGOUT).status_code == 204
    assert _session(hr_admin).grace_successor is None
    assert _refresh(old).status_code == 401
    assert_event("auth.refresh.grace_used", count=0)


def test_grace_is_dead_after_end_all_sessions(anon_api, hr_admin):
    old = login(anon_api, hr_admin).cookies["hrms_rt"].value
    _refresh(old)
    sessions.end_all_sessions(hr_admin, "deactivated")
    assert _session(hr_admin).grace_successor is None
    assert _refresh(old).status_code == 401
    assert_event("auth.refresh.grace_used", count=0)


def test_grace_is_dead_after_a_password_change_elsewhere(hr_admin):
    other = login(anonymous_client(), hr_admin)  # session A (changes the password)
    mine = anonymous_client()
    old = login(mine, hr_admin).cookies["hrms_rt"].value  # session B
    _refresh(old)  # B rotated; grace pending
    changer = bearer(anonymous_client(), other.json()["accessToken"])
    resp = changer.post(
        "/api/v1/auth/password/change",
        {"currentPassword": PASSWORD, "newPassword": "A-brand-new-Passphrase-77"},
    )
    assert resp.status_code == 200
    ended = AuthSession.objects.get(user=hr_admin, revoke_reason="password_changed")
    assert ended.grace_successor is None
    assert _refresh(old).status_code == 401
    assert_event("auth.refresh.grace_used", count=0)


def test_a_different_device_inside_the_window_is_reuse(anon_api, hr_admin):
    old = login(anon_api, hr_admin, HTTP_USER_AGENT=CHROME).cookies["hrms_rt"].value
    assert _refresh(old, HTTP_USER_AGENT=CHROME).status_code == 200
    assert_problem(_refresh(old, HTTP_USER_AGENT=FIREFOX), 401, "TOKEN_REUSED")
    assert _session(hr_admin).revoked_at is not None
    assert _session(hr_admin).grace_successor is None
    assert_event("auth.refresh.grace_used", count=0)
    assert_event("auth.token_reused", count=1)


def test_grace_event_says_same_device_and_carries_no_token(anon_api, hr_admin):
    old = login(anon_api, hr_admin, HTTP_USER_AGENT=CHROME).cookies["hrms_rt"].value
    new = _refresh(old, HTTP_USER_AGENT=CHROME).cookies["hrms_rt"].value
    _refresh(old, HTTP_USER_AGENT=CHROME)
    event = Event.objects.get(event_type="auth.refresh.grace_used")
    assert event.payload["same_device"] is True
    assert old not in str(event.payload) and new not in str(event.payload)
