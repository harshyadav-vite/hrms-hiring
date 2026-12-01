"""C2: login lockout (C03). Failures count even when the email has no account."""

import datetime as dt

import pytest
import time_machine
from django.utils import timezone

from apps.accounts.models import LoginThrottle
from core.models import Event
from core.testing.asserts import assert_event, assert_problem

from .helpers import LOGIN, login

pytestmark = pytest.mark.django_db


def fail(client, email, ip):
    return client.post(
        LOGIN, {"email": email, "password": "definitely-wrong-1"}, format="json", REMOTE_ADDR=ip
    )


def test_five_failures_lock_for_fifteen_minutes_even_with_the_right_password(anon_api, hr_admin):
    for _ in range(5):
        assert_problem(fail(anon_api, hr_admin.email, "10.0.0.1"), 400, "INVALID_CREDENTIALS")
    locked = login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.1")
    body = assert_problem(locked, 429, "LOGIN_LOCKED")
    assert "15" in body["detail"] or "minutes" in body["detail"]
    assert int(locked["Retry-After"]) <= 15 * 60
    assert_event("auth.login_locked", count=2)  # the IP and the email each locked once
    assert Event.objects.filter(event_type="auth.login_failed").count() == 5


def test_lock_ends_after_fifteen_minutes(anon_api, hr_admin):
    start = timezone.now()
    with time_machine.travel(start, tick=False):
        for _ in range(5):
            fail(anon_api, hr_admin.email, "10.0.0.1")
        assert_problem(login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.1"), 429, "LOGIN_LOCKED")
    with time_machine.travel(start + dt.timedelta(minutes=14), tick=False):
        assert_problem(login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.1"), 429, "LOGIN_LOCKED")
    with time_machine.travel(start + dt.timedelta(minutes=16), tick=False):
        assert login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.1").status_code == 200


def test_unknown_and_known_email_get_identical_responses(anon_api, hr_admin):
    """Same status, code and wording at every step, so lockout cannot reveal an account."""

    def run(email, ip):
        out = []
        for _ in range(7):
            resp = fail(anon_api, email, ip)
            body = resp.json()
            out.append((resp.status_code, body["code"], body["title"]))
        return out

    known = run(hr_admin.email, "10.0.0.2")
    unknown = run("ghost@vdtc.co.in", "10.0.0.3")
    assert known == unknown
    assert [s for s, _, _ in known] == [400, 400, 400, 400, 400, 429, 429]


def test_unknown_email_counts_per_email_and_per_ip(anon_api):
    for _ in range(5):
        fail(anon_api, "ghost@vdtc.co.in", "10.0.0.4")
    assert LoginThrottle.objects.filter(scope="ip", key="10.0.0.4").get().locked_until
    assert LoginThrottle.objects.filter(scope="email").get().locked_until
    assert "ghost" not in str(list(LoginThrottle.objects.values()))  # the email is stored hashed


def test_one_ip_trying_many_emails_gets_locked(anon_api, hr_admin):
    for n in range(5):
        fail(anon_api, f"someone{n}@vdtc.co.in", "10.0.0.5")
    assert_problem(login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.5"), 429, "LOGIN_LOCKED")
    assert login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.6").status_code == 200  # another IP: fine


def test_one_email_attacked_from_many_ips_gets_locked(anon_api, hr_admin):
    for n in range(5):
        fail(anon_api, hr_admin.email, f"10.1.0.{n}")
    assert_problem(login(anon_api, hr_admin, REMOTE_ADDR="10.1.0.99"), 429, "LOGIN_LOCKED")


def test_a_success_does_not_reset_the_ip_counter_for_other_emails(anon_api, hr_admin):
    for n in range(3):
        fail(anon_api, f"other{n}@vdtc.co.in", "10.0.0.7")
    assert login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.7").status_code == 200
    fail(anon_api, "other3@vdtc.co.in", "10.0.0.7")
    fail(anon_api, "other4@vdtc.co.in", "10.0.0.7")
    assert_problem(login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.7"), 429, "LOGIN_LOCKED")


def test_a_success_clears_that_emails_own_failures(anon_api, hr_admin):
    for n in range(3):
        fail(anon_api, hr_admin.email, f"10.2.0.{n}")
    assert login(anon_api, hr_admin, REMOTE_ADDR="10.2.0.50").status_code == 200
    for n in range(3):
        fail(anon_api, hr_admin.email, f"10.2.1.{n}")  # 3 more: would be 6 without the reset
    assert login(anon_api, hr_admin, REMOTE_ADDR="10.2.0.51").status_code == 200


def test_failures_older_than_the_window_do_not_count(anon_api, hr_admin):
    start = timezone.now()
    with time_machine.travel(start, tick=False):
        for _ in range(4):
            fail(anon_api, hr_admin.email, "10.0.0.8")
    with time_machine.travel(start + dt.timedelta(minutes=6), tick=False):
        fail(anon_api, hr_admin.email, "10.0.0.8")
        assert login(anon_api, hr_admin, REMOTE_ADDR="10.0.0.8").status_code == 200


def test_no_company_access_does_not_count_as_a_failure(anon_api, make_user):
    user = make_user()
    for _ in range(7):
        assert_problem(login(anon_api, user, REMOTE_ADDR="10.0.0.9"), 403, "NO_COMPANY_ACCESS")
