"""C2 authentication and session (U31). Rows: WEB21-A07, WEB25-A07, API-2.

The lockout, identical-answer, refresh-reuse, idle and absolute-cap rules are proven in the W1 suite
(``tests/integration/w1/test_auth_session.py``) and the reset-link rules in
``tests/integration/w1/test_auth_password.py``; they are referenced as evidence. This module adds the
token-level attacks: algorithm ``none``, a wrong key, a token of another type signed with the right
key, and a revoked ``auth_version``. Password policy is checked against the service directly.

Design note (evidence only): there is no MFA by design (CONTRACTS C01); the controls are the lockout
(C03), the rotating refresh family (C02) and the reset link (C04).
"""

from __future__ import annotations

import datetime as dt

import jwt
import pytest
from django.utils import timezone

from apps.accounts.services import passwords
from core.auth import ACCESS_TYPE, ALGORITHM
from core.errors import DomainError
from core.testing.clients import new_session

pytestmark = pytest.mark.django_db

ME = "/api/v1/me"


def _claims(user, session, *, typ: str = ACCESS_TYPE) -> dict:
    now = timezone.now()
    return {
        "typ": typ,
        "sub": str(user.id),
        "sid": str(session.id),
        "av": user.auth_version,
        "iat": int(now.timestamp()),
        "exp": int((now + dt.timedelta(minutes=5)).timestamp()),
    }


def _client_with(token: str, anon_api):
    anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return anon_api


def test_a07_a_valid_access_token_is_accepted(settings, anon_api, hr_admin):
    """Positive control: the token built the same way as the app's own tokens works."""
    session = new_session(hr_admin)
    token = jwt.encode(_claims(hr_admin, session), settings.JWT_SIGNING_KEY, algorithm=ALGORITHM)
    assert _client_with(token, anon_api).get(ME).status_code == 200


def test_a07_alg_none_is_refused(anon_api, hr_admin):
    session = new_session(hr_admin)
    token = jwt.encode(_claims(hr_admin, session), key=None, algorithm="none")
    assert _client_with(token, anon_api).get(ME).status_code == 401


@pytest.mark.parametrize("algorithm", ["HS512", "HS384"])
def test_a07_other_hmac_algorithms_are_refused(settings, anon_api, hr_admin, algorithm):
    session = new_session(hr_admin)
    token = jwt.encode(_claims(hr_admin, session), settings.JWT_SIGNING_KEY, algorithm=algorithm)
    assert _client_with(token, anon_api).get(ME).status_code == 401


def test_a07_a_token_signed_with_another_key_is_refused(anon_api, hr_admin):
    session = new_session(hr_admin)
    forged = jwt.encode(_claims(hr_admin, session), "not-the-server-key-" * 3, algorithm=ALGORITHM)
    assert _client_with(forged, anon_api).get(ME).status_code == 401


def test_a07_a_token_of_another_type_signed_with_the_right_key_is_refused(settings, anon_api, hr_admin):
    """A reset or status token shares the signing key; it must never authenticate as an access token."""
    session = new_session(hr_admin)
    for typ in ("reset", "refresh", "status", "apply"):
        token = jwt.encode(_claims(hr_admin, session, typ=typ), settings.JWT_SIGNING_KEY, algorithm=ALGORITHM)
        assert _client_with(token, anon_api).get(ME).status_code == 401, typ


def test_a07_a_token_without_a_session_claim_is_refused(settings, anon_api, hr_admin):
    claims = _claims(hr_admin, new_session(hr_admin))
    del claims["sid"]
    token = jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm=ALGORITHM)
    assert _client_with(token, anon_api).get(ME).status_code == 401


def test_a07_an_expired_token_is_refused(settings, anon_api, hr_admin):
    session = new_session(hr_admin)
    claims = _claims(hr_admin, session)
    claims["exp"] = int((timezone.now() - dt.timedelta(minutes=1)).timestamp())
    token = jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm=ALGORITHM)
    assert _client_with(token, anon_api).get(ME).status_code == 401


def test_a07_bumping_auth_version_kills_every_access_token(api, hr_admin):
    client = api(hr_admin)
    assert client.get(ME).status_code == 200
    hr_admin.auth_version += 1
    hr_admin.save(update_fields=["auth_version"])
    assert client.get(ME).status_code == 401


def test_a07_access_token_lifetime_is_nine_hours_at_most(settings):
    assert settings.ACCESS_TOKEN_MINUTES <= 540
    assert settings.SESSION_IDLE_MINUTES == 30


def test_a07_password_policy_needs_twelve_characters_and_refuses_common_ones(make_user, company):
    user = make_user(company=company, roles=["recruiter"], email="policy.check@vdtc.co.in")
    with pytest.raises(DomainError):
        passwords.validate_new_password("Short1!Aa", user)  # 9 characters
    with pytest.raises(DomainError):
        passwords.validate_new_password("password1234", user)  # common, and 12 characters
    with pytest.raises(DomainError):
        passwords.validate_new_password("policy.check@vdtc.co.in", user)  # like the email
    passwords.validate_new_password("Gr33n-Harbour-Lamp-22", user)  # accepted
