import datetime as dt

import jwt
import pytest
from django.conf import settings
from django.test import RequestFactory
from django.urls import path
from django.utils import timezone
from rest_framework.response import Response

from apps.accounts.models import AuthSession
from core.auth import JWTAuthentication, issue_access_token, optional_staff_user
from core.testing.asserts import assert_problem
from core.testing.clients import IdempotentAPIClient, client_for, new_session
from core.views import GlobalAPIView


class WhoAmI(GlobalAPIView):
    def get(self, request):
        return Response({"user_id": str(request.user.pk), "session": str(request.auth.session_id)})


urlpatterns = [path("whoami", WhoAmI.as_view())]
pytestmark = [pytest.mark.urls(__name__), pytest.mark.django_db]


@pytest.fixture
def user(make_user):
    return make_user("staff@example.test")


@pytest.fixture
def session(user):
    return new_session(user)


def bearer(token):
    client = IdempotentAPIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def forge(user, session, **overrides):
    now = timezone.now()
    claims = {
        "typ": "access", "sub": str(user.id), "sid": str(session.id), "av": user.auth_version,
        "iat": int(now.timestamp()), "exp": int((now + dt.timedelta(hours=1)).timestamp()),
    }  # fmt: skip
    claims.update(overrides)
    return jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm="HS256")


def test_valid_token_authenticates(user, session):
    token, expires = issue_access_token(user, session)
    resp = bearer(token).get("/whoami")
    assert resp.status_code == 200 and resp.json()["userId"] == str(user.id)
    assert resp.json()["session"] == str(session.id)
    assert expires > timezone.now()


def test_token_claims_and_lifetime(user, session):
    token, expires = issue_access_token(user, session)
    claims = jwt.decode(token, settings.JWT_SIGNING_KEY, algorithms=["HS256"])
    assert set(claims) == {"typ", "sub", "sid", "av", "iat", "exp"} and claims["typ"] == "access"
    assert claims["sub"] == str(user.id) and claims["sid"] == str(session.id)
    assert claims["av"] == user.auth_version
    assert claims["exp"] - claims["iat"] == settings.ACCESS_TOKEN_MINUTES * 60
    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    assert int(expires.timestamp()) == claims["exp"]


def test_no_header_is_not_authenticated():
    resp = IdempotentAPIClient().get("/whoami")
    assert_problem(resp, 401, "NOT_AUTHENTICATED")
    assert resp["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "header", ["Token abc", "Bearer", "Bearer   ", "Basic Zm9vOmJhcg==", "garbage"]
)
def test_malformed_authorization_header(header):
    client = IdempotentAPIClient()
    client.credentials(HTTP_AUTHORIZATION=header)
    assert_problem(client.get("/whoami"), 401, "TOKEN_INVALID")


def test_garbage_token():
    assert_problem(bearer("not.a.jwt").get("/whoami"), 401, "TOKEN_INVALID")


def test_wrong_signature(user, session):
    token = jwt.encode(
        {"sub": str(user.id), "sid": str(session.id), "av": 1, "iat": 1, "exp": 9999999999},
        "some-other-signing-key-that-is-long-enough", algorithm="HS256",
    )  # fmt: skip
    assert_problem(bearer(token).get("/whoami"), 401, "TOKEN_INVALID")


def test_alg_none_is_refused(user, session):
    token = jwt.encode(
        {"sub": str(user.id), "sid": str(session.id), "av": 1, "iat": 1, "exp": 9999999999},
        None, algorithm="none",
    )  # fmt: skip
    assert_problem(bearer(token).get("/whoami"), 401, "TOKEN_INVALID")


@pytest.mark.parametrize("missing", ["typ", "sub", "sid", "av", "exp", "iat"])
def test_missing_claims(user, session, missing):
    now = timezone.now()
    claims = {
        "typ": "access", "sub": str(user.id), "sid": str(session.id), "av": 1,
        "iat": int(now.timestamp()), "exp": int(now.timestamp()) + 600,
    }  # fmt: skip
    del claims[missing]
    token = jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm="HS256")
    assert_problem(bearer(token).get("/whoami"), 401, "TOKEN_INVALID")


def test_non_uuid_subject(user, session):
    assert_problem(
        bearer(forge(user, session, sub="not-a-uuid")).get("/whoami"), 401, "TOKEN_INVALID"
    )


def test_expired_token(user, session, freeze_ist):
    freeze_ist("30-11-2026 10:00")
    token, _ = issue_access_token(user, session)
    freeze_ist("30-11-2026 20:00")  # 10 h later: past the 9 h token life
    assert_problem(bearer(token).get("/whoami"), 401, "TOKEN_EXPIRED")


def test_auth_version_bump_revokes_every_token(user, session):
    token, _ = issue_access_token(user, session)
    user.auth_version += 1
    user.save()
    assert_problem(bearer(token).get("/whoami"), 401, "SESSION_REVOKED")


def test_inactive_user_is_refused(user, session):
    token, _ = issue_access_token(user, session)
    user.status = "inactive"
    user.save()
    assert_problem(bearer(token).get("/whoami"), 401, "SESSION_REVOKED")


def test_deleted_user_is_refused(user, session):
    token = forge(user, session, sub="00000000-0000-7000-8000-000000000000")
    assert_problem(bearer(token).get("/whoami"), 401, "SESSION_REVOKED")


def test_revoked_session(user, session):
    token, _ = issue_access_token(user, session)
    session.revoked_at = timezone.now()
    session.save()
    assert_problem(bearer(token).get("/whoami"), 401, "SESSION_EXPIRED")


def test_absolute_expiry(user, session):
    token, _ = issue_access_token(user, session)
    session.absolute_expires_at = timezone.now() - dt.timedelta(seconds=1)
    session.save()
    assert_problem(bearer(token).get("/whoami"), 401, "SESSION_EXPIRED")


def test_unknown_session_and_other_users_session(user, session, make_user):
    other_session = new_session(make_user("someone.else@example.test"))
    assert_problem(bearer(forge(user, other_session)).get("/whoami"), 401, "SESSION_EXPIRED")
    gone = type("Gone", (), {"id": session.id})()  # the row's id survives only in the token
    session.delete()
    assert_problem(bearer(forge(user, gone)).get("/whoami"), 401, "SESSION_EXPIRED")


def test_idle_session(user, session):
    token, _ = issue_access_token(user, session)
    AuthSession.objects.filter(pk=session.pk).update(
        last_seen_at=timezone.now() - dt.timedelta(minutes=settings.SESSION_IDLE_MINUTES, seconds=5)
    )
    assert_problem(bearer(token).get("/whoami"), 401, "SESSION_IDLE")


def test_last_seen_is_throttled_to_once_a_minute(user, session):
    client = client_for(user, session=session)
    stale = timezone.now() - dt.timedelta(minutes=5)
    AuthSession.objects.filter(pk=session.pk).update(last_seen_at=stale)
    assert client.get("/whoami").status_code == 200
    first = AuthSession.objects.get(pk=session.pk).last_seen_at
    assert first > stale
    assert client.get("/whoami").status_code == 200
    assert AuthSession.objects.get(pk=session.pk).last_seen_at == first  # inside 60 s: untouched


def test_background_poll_does_not_count_as_activity(user, session):
    client = client_for(user, session=session)
    stale = timezone.now() - dt.timedelta(minutes=5)
    AuthSession.objects.filter(pk=session.pk).update(last_seen_at=stale)
    assert client.get("/whoami", HTTP_X_HRMS_BACKGROUND="1").status_code == 200
    assert AuthSession.objects.get(pk=session.pk).last_seen_at == stale


def test_optional_staff_user(user, session):
    factory = RequestFactory()
    token, _ = issue_access_token(user, session)
    assert optional_staff_user(factory.get("/x", HTTP_AUTHORIZATION=f"Bearer {token}")) == user
    assert optional_staff_user(factory.get("/x")) is None
    assert optional_staff_user(factory.get("/x", HTTP_AUTHORIZATION="Bearer junk")) is None
    user.auth_version += 1
    user.save()
    assert optional_staff_user(factory.get("/x", HTTP_AUTHORIZATION=f"Bearer {token}")) is None


def test_authenticate_header_is_bearer():
    assert JWTAuthentication().authenticate_header(None) == "Bearer"


@pytest.mark.parametrize("typ", ["refresh", "reset", "candidate", "ACCESS", "", None, 1])
def test_a_token_of_another_type_signed_with_the_same_key_is_refused(user, session, typ):
    """Anything else the platform signs with JWT_SIGNING_KEY (reset, apply or status tokens, a
    refresh token) must never work as an access token, even with perfectly valid claims."""
    assert_problem(bearer(forge(user, session, typ=typ)).get("/whoami"), 401, "TOKEN_INVALID")
    assert (
        bearer(forge(user, session)).get("/whoami").status_code == 200
    )  # the same claims with typ=access


def test_a_token_without_typ_is_refused(user, session):
    now = timezone.now()
    legacy = jwt.encode(
        {"sub": str(user.id), "sid": str(session.id), "av": 1, "iat": int(now.timestamp()),
         "exp": int(now.timestamp()) + 600},
        settings.JWT_SIGNING_KEY, algorithm="HS256",
    )  # fmt: skip
    assert_problem(bearer(legacy).get("/whoami"), 401, "TOKEN_INVALID")
