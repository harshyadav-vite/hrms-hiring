"""C2: password policy, change, forgot / reset, and the forced-change gate (C08, AS-11)."""

import datetime as dt
import re

import pytest
import time_machine
from django.utils import timezone

from apps.accounts.models import AuthSession, PasswordResetToken, User
from core.crypto import token_hash
from core.models import Event
from core.testing.asserts import assert_event, assert_problem
from core.testing.clients import anonymous_client, client_for

from .helpers import ME, PASSWORD, bearer, login

pytestmark = pytest.mark.django_db

CHANGE = "/api/v1/auth/password/change"
FORGOT = "/api/v1/auth/password/forgot"
RESET = "/api/v1/auth/password/reset"
STRONG = "A-brand-new-Passphrase-77"
COMPANY_ENDPOINT = "/api/v1/c/vdtc/imports/departments/schema"


def reset_token_from(mail_outbox) -> str:
    message = mail_outbox.for_type("staff_password_reset")[-1]
    return re.search(r"/reset-password/([A-Za-z0-9_\-]+)", message.body_html).group(1)


# --- policy ---


@pytest.mark.parametrize(
    "password",
    ["Short-1!", "qwerty123456", "1q2w3e4r5t6y", "a" * 129],
    ids=["too-short", "common", "common-keyboard", "too-long"],
)
def test_weak_passwords_are_refused_with_field_errors(api, hr_admin, password):
    body = assert_problem(
        api(hr_admin).post(CHANGE, {"currentPassword": PASSWORD, "newPassword": password}),
        400,
        "PASSWORD_WEAK" if len(password) <= 129 else "VALIDATION_ERROR",
    )
    assert "newPassword" in body["fieldErrors"]


@pytest.mark.parametrize("variant", ["{email}", "{EMAIL}1", "x{email}"])
def test_password_similar_to_the_email_is_refused(api, hr_admin, variant):
    weak = variant.format(email=hr_admin.email, EMAIL=hr_admin.email.upper())
    body = assert_problem(
        api(hr_admin).post(CHANGE, {"currentPassword": PASSWORD, "newPassword": weak}),
        400,
        "PASSWORD_WEAK",
    )
    assert body["fieldErrors"]["newPassword"]


# --- change ---


def test_change_password_clears_forced_change_ends_other_sessions_and_returns_a_token(
    anon_api, make_user, company
):
    user = make_user(company=company, roles=["recruiter"])
    other_session = bearer(
        anonymous_client(), login(anonymous_client(), user).json()["accessToken"]
    )
    first = login(anon_api, user)
    User.objects.filter(pk=user.pk).update(must_change_password=True)
    client = bearer(anonymous_client(), first.json()["accessToken"])
    resp = client.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": STRONG})
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"accessToken", "accessExpiresAt", "mustChangePassword"}
    assert body["mustChangePassword"] is False
    user.refresh_from_db()
    assert user.must_change_password is False and user.check_password(STRONG)
    assert_event("auth.password_changed")
    # the new token works at once; the other session is over; the old password is gone
    assert bearer(anonymous_client(), body["accessToken"]).get(ME).status_code == 200
    assert_problem(other_session.get(ME), 401, "SESSION_EXPIRED")
    assert client.get(ME).status_code == 200  # the session that changed it continues
    assert_problem(login(anonymous_client(), user), 400, "INVALID_CREDENTIALS")
    assert login(anonymous_client(), user, STRONG).status_code == 200
    assert "hrms_rt" not in resp.cookies  # refresh cookie is not touched


def test_change_password_runs_twice(api, hr_admin):
    client = api(hr_admin)
    payload = {"currentPassword": PASSWORD, "newPassword": STRONG}
    assert client.post(CHANGE, payload).status_code == 200
    assert_problem(client.post(CHANGE, payload), 400, "PASSWORD_WRONG")  # current is now STRONG
    hr_admin.refresh_from_db()
    assert hr_admin.check_password(STRONG)
    assert Event.objects.filter(event_type="auth.password_changed").count() == 1


def test_change_password_needs_the_current_password(api, hr_admin):
    body = assert_problem(
        api(hr_admin).post(CHANGE, {"currentPassword": "nope-nope-nope", "newPassword": STRONG}),
        400,
        "PASSWORD_WRONG",
    )
    assert "currentPassword" in body["fieldErrors"]
    hr_admin.refresh_from_db()
    assert hr_admin.check_password(PASSWORD)


def test_new_password_must_differ_from_the_current_one(api, hr_admin):
    assert_problem(
        api(hr_admin).post(CHANGE, {"currentPassword": PASSWORD, "newPassword": PASSWORD}),
        400,
        "PASSWORD_WEAK",
    )


def test_change_password_requires_sign_in(anon_api):
    assert_problem(
        anon_api.post(CHANGE, {"currentPassword": "x", "newPassword": STRONG}),
        401,
        "NOT_AUTHENTICATED",
    )


# --- forced first-login change (C08, AS-11) ---


def test_must_change_password_blocks_everything_except_me_change_and_logout(
    anon_api, make_user, company
):
    user = make_user(company=company, roles=["hr_admin"])
    User.objects.filter(pk=user.pk).update(must_change_password=True)
    resp = login(anon_api, user)
    assert resp.json()["mustChangePassword"] is True
    client = bearer(anonymous_client(), resp.json()["accessToken"])

    for url in ("/api/v1/notifications", "/api/v1/notifications/unread-count", COMPANY_ENDPOINT):
        assert_problem(client.get(url), 403, "PASSWORD_CHANGE_REQUIRED")
    assert_problem(client.post("/api/v1/notifications/read-all"), 403, "PASSWORD_CHANGE_REQUIRED")

    me = client.get(ME)
    assert me.status_code == 200 and me.json()["user"]["mustChangePassword"] is True
    changed = client.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": STRONG})
    assert changed.status_code == 200
    fresh = bearer(anonymous_client(), changed.json()["accessToken"])
    assert fresh.get("/api/v1/notifications/unread-count").status_code == 200  # cleared
    assert client.post("/api/v1/auth/logout").status_code == 204


def test_logout_and_refresh_work_while_a_change_is_pending(anon_api, make_user, company):
    user = make_user(company=company, roles=["hr_admin"])
    User.objects.filter(pk=user.pk).update(must_change_password=True)
    login(anon_api, user)
    assert anon_api.post("/api/v1/auth/refresh").status_code == 200
    assert anon_api.post("/api/v1/auth/logout").status_code == 204


def test_not_blocked_without_the_flag(api, hr_admin):
    assert api(hr_admin).get("/api/v1/notifications/unread-count").status_code == 200


# --- forgot / reset ---


def test_forgot_is_202_for_known_and_unknown_emails_alike(anon_api, hr_admin, mail_outbox):
    known = anon_api.post(FORGOT, {"email": hr_admin.email})
    unknown = anon_api.post(FORGOT, {"email": "ghost@vdtc.co.in"})
    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content
    assert len(mail_outbox.for_type("staff_password_reset")) == 1  # only the real account
    assert mail_outbox.last.to == [hr_admin.email]


def test_reset_link_is_single_use_and_stored_hashed(anon_api, hr_admin, mail_outbox):
    anon_api.post(FORGOT, {"email": hr_admin.email.upper()})
    token = reset_token_from(mail_outbox)
    row = PasswordResetToken.objects.get(user=hr_admin)
    assert row.token_hash == token_hash(token) and token not in row.token_hash
    assert abs(row.expires_at - row.created_at - dt.timedelta(minutes=30)) < dt.timedelta(seconds=5)
    # first use works, the second run is refused (runs twice)
    assert anon_api.post(RESET, {"token": token, "newPassword": STRONG}).status_code == 204
    assert_problem(
        anon_api.post(RESET, {"token": token, "newPassword": "Another-Pass-Phrase-9"}),
        400,
        "RESET_TOKEN_INVALID",
    )
    hr_admin.refresh_from_db()
    assert hr_admin.check_password(STRONG)
    assert_event("auth.password_reset", count=1)


def test_reset_ends_every_session_and_clears_forced_change(anon_api, hr_admin, mail_outbox):
    token_pair = login(anon_api, hr_admin).json()
    User.objects.filter(pk=hr_admin.pk).update(must_change_password=True)
    anon_api.post(FORGOT, {"email": hr_admin.email})
    anonymous_client().post(RESET, {"token": reset_token_from(mail_outbox), "newPassword": STRONG})
    old = bearer(anonymous_client(), token_pair["accessToken"])
    assert_problem(old.get(ME), 401, "SESSION_REVOKED")
    assert AuthSession.objects.filter(user=hr_admin, revoked_at__isnull=True).count() == 0
    hr_admin.refresh_from_db()
    assert hr_admin.must_change_password is False
    assert login(anonymous_client(), hr_admin, STRONG).status_code == 200


def test_expired_link_is_refused(anon_api, hr_admin, mail_outbox):
    start = timezone.now()
    with time_machine.travel(start, tick=False):
        anon_api.post(FORGOT, {"email": hr_admin.email})
        token = reset_token_from(mail_outbox)
    with time_machine.travel(start + dt.timedelta(minutes=31), tick=False):
        assert_problem(
            anon_api.post(RESET, {"token": token, "newPassword": STRONG}),
            400,
            "RESET_TOKEN_INVALID",
        )
    with time_machine.travel(start + dt.timedelta(minutes=29), tick=False):
        assert anon_api.post(RESET, {"token": token, "newPassword": STRONG}).status_code == 204


def test_weak_password_does_not_use_the_link_up(anon_api, hr_admin, mail_outbox):
    anon_api.post(FORGOT, {"email": hr_admin.email})
    token = reset_token_from(mail_outbox)
    body = assert_problem(
        anon_api.post(RESET, {"token": token, "newPassword": "short"}), 400, "PASSWORD_WEAK"
    )
    assert "newPassword" in body["fieldErrors"]
    assert anon_api.post(RESET, {"token": token, "newPassword": STRONG}).status_code == 204


def test_unknown_token_is_refused(anon_api):
    assert_problem(
        anon_api.post(RESET, {"token": "nonsense-token-value", "newPassword": STRONG}),
        400,
        "RESET_TOKEN_INVALID",
    )


def test_a_newer_link_replaces_the_older_one(anon_api, hr_admin, mail_outbox):
    anon_api.post(FORGOT, {"email": hr_admin.email})
    first = reset_token_from(mail_outbox)
    anon_api.post(FORGOT, {"email": hr_admin.email})
    second = reset_token_from(mail_outbox)
    assert first != second
    assert_problem(
        anon_api.post(RESET, {"token": first, "newPassword": STRONG}), 400, "RESET_TOKEN_INVALID"
    )
    assert anon_api.post(RESET, {"token": second, "newPassword": STRONG}).status_code == 204


def test_deactivated_user_gets_no_link_and_cannot_use_an_old_one(anon_api, hr_admin, mail_outbox):
    anon_api.post(FORGOT, {"email": hr_admin.email})
    token = reset_token_from(mail_outbox)
    hr_admin.status = "inactive"
    hr_admin.save()
    assert_problem(
        anon_api.post(RESET, {"token": token, "newPassword": STRONG}), 400, "RESET_TOKEN_INVALID"
    )
    anon_api.post(FORGOT, {"email": hr_admin.email})
    assert len(mail_outbox.for_type("staff_password_reset")) == 1


def test_forgot_is_rate_limited_per_email_and_per_ip(anon_api, hr_admin):
    for _ in range(5):
        assert anon_api.post(FORGOT, {"email": hr_admin.email}).status_code == 202
    assert_problem(anon_api.post(FORGOT, {"email": hr_admin.email}), 429, "RATE_LIMITED")
    # unknown emails are limited the same way (no oracle)
    for _ in range(5):
        anon_api.post(FORGOT, {"email": "ghost@vdtc.co.in"})
    assert_problem(anon_api.post(FORGOT, {"email": "ghost@vdtc.co.in"}), 429, "RATE_LIMITED")
    for n in range(20):
        anonymous_client().post(FORGOT, {"email": f"x{n}@vdtc.co.in"}, REMOTE_ADDR="10.9.9.9")
    assert_problem(
        anonymous_client().post(FORGOT, {"email": "y@vdtc.co.in"}, REMOTE_ADDR="10.9.9.9"),
        429,
        "RATE_LIMITED",
    )


def test_no_secret_reaches_events_or_the_idempotent_replay(anon_api, hr_admin, mail_outbox):
    anon_api.post(FORGOT, {"email": hr_admin.email}, HTTP_IDEMPOTENCY_KEY="forgot-key-0001")
    token = reset_token_from(mail_outbox)
    anon_api.post(
        RESET, {"token": token, "newPassword": STRONG}, HTTP_IDEMPOTENCY_KEY="reset-key-00001"
    )
    blob = " ".join(str(e.payload) for e in Event.objects.all())
    assert token not in blob and STRONG not in blob
    again = anon_api.post(
        RESET, {"token": token, "newPassword": STRONG}, HTTP_IDEMPOTENCY_KEY="reset-key-00001"
    )
    assert again.status_code == 204 and again["Idempotent-Replay"] == "true"


def test_user_with_no_password_can_set_one_through_reset(anon_api, make_user, company, mail_outbox):
    user = make_user(company=company, roles=["recruiter"])
    user.set_unusable_password()
    user.save()
    anon_api.post(FORGOT, {"email": user.email})
    assert (
        anon_api.post(
            RESET, {"token": reset_token_from(mail_outbox), "newPassword": STRONG}
        ).status_code
        == 204
    )
    assert login(anonymous_client(), user, STRONG).status_code == 200
    assert client_for(user)  # keeps the helper import honest
