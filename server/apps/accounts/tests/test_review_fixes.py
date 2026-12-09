"""C6: security review fixes M1 and L1 to L6."""

import datetime as dt
import json
import re
from io import StringIO

import pytest
import time_machine
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts import tasks
from apps.accounts.models import LoginThrottle, PasswordResetToken, User
from core.models import Event, IdempotencyRecord
from core.testing.asserts import assert_event, assert_problem

from .helpers import LOGIN, LOGOUT, PASSWORD, REFRESH, login

pytestmark = pytest.mark.django_db

FORGOT = "/api/v1/auth/password/forgot"
RESET = "/api/v1/auth/password/reset"
CHANGE = "/api/v1/auth/password/change"
USERS = "/api/v1/users"
STRONG = "A-brand-new-Passphrase-77"


def link_token(mail_outbox) -> str:
    message = mail_outbox.for_type("staff_password_reset")[-1]
    return re.search(r"/reset-password/([A-Za-z0-9_\-]+)", message.body_html).group(1)


# --- M1: a change of password or email ends every outstanding reset link ---


def test_changing_the_password_expires_outstanding_reset_links(
    api, anon_api, hr_admin, mail_outbox
):
    anon_api.post(FORGOT, {"email": hr_admin.email})
    token = link_token(mail_outbox)
    resp = api(hr_admin).post(CHANGE, {"currentPassword": PASSWORD, "newPassword": STRONG})
    assert resp.status_code == 200
    assert not PasswordResetToken.objects.filter(
        user=hr_admin, expires_at__gt=timezone.now()
    ).exists()
    assert_problem(
        anon_api.post(RESET, {"token": token, "newPassword": "Another-Phrase-For-Reset-5"}),
        400,
        "RESET_TOKEN_INVALID",
    )
    hr_admin.refresh_from_db()
    assert hr_admin.check_password(STRONG)


def test_an_admin_reset_expires_outstanding_reset_links(
    api, tech_admin, anon_api, hr_admin, mail_outbox
):
    anon_api.post(FORGOT, {"email": hr_admin.email})
    token = link_token(mail_outbox)
    resp = api(tech_admin).post(
        f"{USERS}/{hr_admin.id}/reset-password", {"temporaryPassword": STRONG}
    )
    assert resp.status_code == 204
    assert_problem(
        anon_api.post(RESET, {"token": token, "newPassword": "Another-Phrase-For-Reset-5"}),
        400,
        "RESET_TOKEN_INVALID",
    )
    hr_admin.refresh_from_db()
    assert hr_admin.check_password(STRONG) and hr_admin.must_change_password


def test_changing_the_email_expires_outstanding_reset_links(
    api, tech_admin, anon_api, hr_admin, mail_outbox
):
    anon_api.post(FORGOT, {"email": hr_admin.email})
    token = link_token(mail_outbox)
    resp = api(tech_admin).patch(f"{USERS}/{hr_admin.id}", {"email": "new.address@vdtc.co.in"})
    assert resp.status_code == 200
    assert_problem(
        anon_api.post(RESET, {"token": token, "newPassword": STRONG}), 400, "RESET_TOKEN_INVALID"
    )
    hr_admin.refresh_from_db()
    assert hr_admin.email == "new.address@vdtc.co.in" and hr_admin.check_password(PASSWORD)


def test_other_edits_leave_reset_links_alone(api, tech_admin, anon_api, hr_admin, mail_outbox):
    anon_api.post(FORGOT, {"email": hr_admin.email})
    token = link_token(mail_outbox)
    api(tech_admin).patch(f"{USERS}/{hr_admin.id}", {"fullName": "Only The Name"})
    assert anon_api.post(RESET, {"token": token, "newPassword": STRONG}).status_code == 204


# --- L1: password-carrying writes are never fingerprinted by the idempotency table ---


def test_password_carrying_requests_leave_no_idempotency_record(
    api, tech_admin, anon_api, hr_admin, make_user, company, mail_outbox
):
    admin = api(tech_admin)
    admin.post(
        USERS,
        {
            "fullName": "Neha Rao",
            "email": "neha@vdtc.co.in",
            "employeeId": "E-5",
            "initialPassword": STRONG,
        },
    )
    target = make_user(company=company, roles=["recruiter"])
    admin.post(f"{USERS}/{target.id}/reset-password", {"temporaryPassword": STRONG + "x"})
    api(hr_admin).post(CHANGE, {"currentPassword": PASSWORD, "newPassword": STRONG})
    anon_api.post(FORGOT, {"email": target.email})
    anon_api.post(RESET, {"token": link_token(mail_outbox), "newPassword": STRONG + "yz"})
    paths = set(IdempotencyRecord.objects.values_list("path", flat=True))
    assert not [
        p for p in paths if p.endswith(("/reset", "/change", "/reset-password")) or p == USERS
    ]
    assert "/api/v1/auth/password/forgot" in paths  # email only: still protected as before


def test_replaying_a_password_write_with_the_same_key_is_not_stored(
    api, tech_admin, make_user, company
):
    target = make_user(company=company, roles=["recruiter"])
    url = f"{USERS}/{target.id}/reset-password"
    admin = api(tech_admin)
    first = admin.post(url, {"temporaryPassword": STRONG}, HTTP_IDEMPOTENCY_KEY="admin-reset-0001")
    again = admin.post(url, {"temporaryPassword": STRONG}, HTTP_IDEMPOTENCY_KEY="admin-reset-0001")
    assert first.status_code == 204 and again.status_code == 204
    assert "Idempotent-Replay" not in again
    assert not IdempotencyRecord.objects.filter(path=url).exists()


# --- L2: forgot password takes the same path for known and unknown emails ---


def test_forgot_queues_the_same_work_for_known_and_unknown_emails(anon_api, hr_admin, monkeypatch):
    queued = []
    monkeypatch.setattr("core.jobs.enqueue_on_commit", lambda task, **kw: queued.append((task, kw)))
    counts = []
    answers = []
    for email in (hr_admin.email, "ghost@vdtc.co.in"):
        with CaptureQueriesContext(connection) as queries:
            resp = anon_api.post(FORGOT, {"email": email}, REMOTE_ADDR="10.4.4.4")
        counts.append(len(queries))
        answers.append((resp.status_code, resp.content))
    assert answers[0] == answers[1] and answers[0][0] == 202
    assert counts[0] == counts[1]  # the web request does no account lookup at all
    assert [task for task, _ in queued] == [tasks.send_password_reset] * 2
    assert [sorted(kw) for _, kw in queued] == [["email", "ip"]] * 2
    assert (
        not PasswordResetToken.objects.exists()
        and not Event.objects.filter(event_type="auth.password_reset_requested").exists()
    )


def test_the_worker_makes_a_link_only_for_a_real_active_account(hr_admin, mail_outbox):
    assert tasks.send_password_reset(email="ghost@vdtc.co.in", ip="10.1.1.1") is False
    assert not PasswordResetToken.objects.exists() and len(mail_outbox) == 0
    assert tasks.send_password_reset(email=hr_admin.email.upper(), ip="10.1.1.1") is True
    row = PasswordResetToken.objects.get(user=hr_admin)
    assert (
        str(row.requested_ip) == "10.1.1.1"
        and len(mail_outbox.for_type("staff_password_reset")) == 1
    )
    event = Event.objects.get(event_type="auth.password_reset_requested")
    assert event.source == "celery" and event.actor_id == hr_admin.id
    assert "token" not in str(event.payload)


def test_forgot_is_enqueued_on_commit_not_inline(
    anon_api, hr_admin, monkeypatch, django_capture_on_commit_callbacks, mail_outbox
):
    """The request itself never creates the link: it is queued and only runs after commit."""
    monkeypatch.undo()  # drop the test-suite shortcut that runs the task at once
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        assert anon_api.post(FORGOT, {"email": hr_admin.email}).status_code == 202
    # the request wrapper adds its own commit marker hook; the queued job is the other one
    queued = [c for c in callbacks if getattr(c, "__name__", "") != "_mark_committed"]
    assert len(queued) == 1 and not PasswordResetToken.objects.exists()
    for callback in callbacks:
        callback()
    assert len(mail_outbox.for_type("staff_password_reset")) == 1


# --- L3: bulk deactivate events carry IP and browser ---


def test_each_bulk_deactivation_event_carries_ip_and_user_agent(
    api, tech_admin, make_user, company
):
    one = make_user(company=company, roles=["recruiter"])
    two = make_user(company=company, roles=["recruiter"])
    resp = api(tech_admin).post(
        f"{USERS}/bulk/deactivate",
        {"ids": [str(one.id), str(two.id)], "reason": "Clean-up"},
        REMOTE_ADDR="10.8.8.8",
        HTTP_USER_AGENT="Bulk-Test-Agent/1.0",
    )
    assert resp.json()["succeeded"] == 2
    events = Event.objects.filter(event_type="accounts.user.deactivated")
    assert events.count() == 2
    for event in events:
        assert str(event.ip) == "10.8.8.8" and event.user_agent == "Bulk-Test-Agent/1.0"
        assert event.actor_id == tech_admin.id
    summary = Event.objects.get(event_type="accounts.user.bulk_deactivated")
    assert str(summary.ip) == "10.8.8.8"


# --- L4: wrong current password on "change password" locks (5 in 5 minutes, 15 minutes) ---


def wrong(client, ip="10.3.3.3"):
    return client.post(
        CHANGE,
        {"currentPassword": "definitely-not-it-1", "newPassword": STRONG},
        REMOTE_ADDR=ip,
    )


def test_five_wrong_current_passwords_lock_the_change_for_fifteen_minutes(api, hr_admin):
    client = api(hr_admin)
    for _ in range(5):
        assert_problem(wrong(client), 400, "PASSWORD_WRONG")
    right = client.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": STRONG})
    body = assert_problem(right, 429, "LOGIN_LOCKED")
    assert "minutes" in body["detail"] and int(right["Retry-After"]) <= 15 * 60
    hr_admin.refresh_from_db()
    assert hr_admin.check_password(PASSWORD)  # still the old one: the locked call changed nothing
    assert Event.objects.filter(event_type="auth.password_change_failed").count() == 5
    assert_event("auth.password_change_locked", count=1)
    failed = Event.objects.filter(event_type="auth.password_change_failed").first()
    assert str(failed.ip) == "10.3.3.3" and failed.actor_id == hr_admin.id


def test_the_change_lock_ends_and_is_per_user(api, hr_admin, recruiter):
    start = timezone.now()
    with time_machine.travel(start, tick=False):
        client = api(hr_admin)  # signed in inside the frozen clock: its token is not future-dated
        for _ in range(5):
            wrong(client)
        assert_problem(wrong(client), 429, "LOGIN_LOCKED")
        other = api(recruiter)  # somebody else is not affected
        assert_problem(wrong(other), 400, "PASSWORD_WRONG")
    with time_machine.travel(start + dt.timedelta(minutes=16), tick=False):
        resp = client.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": STRONG})
        assert resp.status_code == 200


def test_a_successful_change_clears_the_wrong_password_count(api, hr_admin):
    client = api(hr_admin)
    for _ in range(3):
        wrong(client)
    assert (
        client.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": STRONG}).status_code == 200
    )
    for _ in range(3):
        assert_problem(
            wrong(client), 400, "PASSWORD_WRONG"
        )  # would be locked at 5 without the reset
    assert not LoginThrottle.objects.filter(scope="pwchange", locked_until__isnull=False).exists()


def test_the_change_lock_does_not_touch_sign_in(api, anon_api, hr_admin):
    client = api(hr_admin)
    for _ in range(5):
        wrong(client)
    assert login(anon_api, hr_admin).status_code == 200


# --- L5: the auth endpoints accept JSON only ---


FORM = "application/x-www-form-urlencoded"


@pytest.mark.parametrize("url", [LOGIN, FORGOT, RESET, REFRESH, LOGOUT])
def test_form_posts_are_refused_before_anything_happens(anon_api, hr_admin, url):
    body = f"email={hr_admin.email}&password={PASSWORD}&token=x&newPassword={STRONG}"
    resp = anon_api.post(url, body, content_type=FORM)
    assert_problem(resp, 415, "UNSUPPORTED_MEDIA_TYPE")
    assert "hrms_rt" not in resp.cookies
    assert not Event.objects.exists() and not LoginThrottle.objects.exists()


@pytest.mark.parametrize("url", [LOGIN, FORGOT, RESET])
def test_multipart_posts_are_refused(anon_api, hr_admin, url):
    resp = anon_api.post(url, {"email": hr_admin.email, "password": PASSWORD}, format="multipart")
    assert_problem(resp, 415, "UNSUPPORTED_MEDIA_TYPE")


def test_plain_json_and_charset_json_still_work(anon_api, hr_admin):
    ok = anon_api.post(
        LOGIN,
        json.dumps({"email": hr_admin.email, "password": PASSWORD}),
        content_type="application/json; charset=utf-8",
    )
    assert ok.status_code == 200
    assert anon_api.post(LOGOUT).status_code == 204  # no body, no content type: fine


# --- L6: bootstrap does nothing while any active technical admin exists ---


@pytest.fixture
def ta_env(settings):
    settings.TECHNICAL_ADMIN_EMAIL = "tech@vite.co.in"
    settings.TECHNICAL_ADMIN_NAME = "Technical Admin"
    settings.TECHNICAL_ADMIN_INITIAL_PASSWORD = "Bootstrap-Initial-Pass-42"
    return settings


def run_bootstrap() -> str:
    out = StringIO()
    call_command("bootstrap_technical_admin", stdout=out)
    return out.getvalue()


def test_bootstrap_does_nothing_when_another_active_admin_exists(ta_env, make_user):
    make_user("someone.else@vdtc.co.in", is_technical_admin=True)
    output = run_bootstrap()
    assert "already exists" in output
    assert not User.objects.filter(email="tech@vite.co.in").exists()
    assert User.objects.count() == 1


def test_bootstrap_creates_the_admin_when_the_only_admin_is_deactivated(ta_env, make_user):
    old = make_user("old.admin@vdtc.co.in", is_technical_admin=True)
    User.objects.filter(pk=old.pk).update(status="inactive")
    assert "Created" in run_bootstrap()
    assert User.objects.get(email="tech@vite.co.in").is_technical_admin


def test_bootstrap_still_leaves_a_non_admin_with_that_email_alone(ta_env, make_user):
    user = make_user("tech@vite.co.in")
    assert "nothing changed" in run_bootstrap()
    user.refresh_from_db()
    assert not user.is_technical_admin
