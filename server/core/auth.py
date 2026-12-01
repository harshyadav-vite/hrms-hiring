"""Access tokens and the JWT authentication class (CONTRACTS section 4.7).

Login, refresh and logout flows live in ``apps.accounts`` (U04). This module only issues and
verifies the short-lived access token and enforces session state on every request:

* bad / expired token -> 401 ``TOKEN_INVALID`` / ``TOKEN_EXPIRED``
* user inactive, or token ``av`` != ``user.auth_version`` -> 401 ``SESSION_REVOKED``
* session missing, revoked or past its absolute expiry -> 401 ``SESSION_EXPIRED``
* idle longer than ``SESSION_IDLE_MINUTES`` -> 401 ``SESSION_IDLE``

``session.last_seen_at`` is moved at most once a minute. Background polls (the notification bell)
send ``X-HRMS-Background: 1`` and do not count as activity, so polling cannot keep an idle session
alive.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from uuid import UUID

import jwt
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication

from apps.accounts.models import AuthSession, User
from core.errors import Unauthenticated

ALGORITHM = "HS256"
ACCESS_TYPE = "access"  # any other token signed with the same key (reset, refresh...) is refused
LAST_SEEN_THROTTLE_SECONDS = 60
BACKGROUND_HEADER = "X-HRMS-Background"


@dataclass(frozen=True)
class AccessAuth:
    """``request.auth``: what the verified token says about this request."""

    session_id: UUID
    session: AuthSession
    expires_at: dt.datetime


def _signing_key() -> str:
    key = settings.JWT_SIGNING_KEY
    if not key:
        raise ImproperlyConfigured("JWT_SIGNING_KEY is not set — copy .env.example")
    return key


def issue_access_token(user: User, session: AuthSession) -> tuple[str, dt.datetime]:
    now = timezone.now()
    expires_at = now + dt.timedelta(minutes=settings.ACCESS_TOKEN_MINUTES)
    claims = {
        "typ": ACCESS_TYPE,
        "sub": str(user.id),
        "sid": str(session.id),
        "av": user.auth_version,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(claims, _signing_key(), algorithm=ALGORITHM), expires_at


def _fail(code: str, detail: str) -> Unauthenticated:
    return Unauthenticated(detail, code=code)


def _decode(token: str) -> dict:
    try:
        return jwt.decode(
            token,
            _signing_key(),
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "sid", "av", "iat", "typ"]},
        )
    except jwt.ExpiredSignatureError:
        raise _fail("TOKEN_EXPIRED", "Your sign-in has expired. Please sign in again.") from None
    except jwt.InvalidTokenError:
        raise _fail("TOKEN_INVALID", "Your sign-in is not valid. Please sign in again.") from None


class JWTAuthentication(BaseAuthentication):
    """Bearer-token authentication. No header means anonymous (permissions decide)."""

    def authenticate_header(self, request) -> str:
        return "Bearer"

    def authenticate(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header:
            return None
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise _fail("TOKEN_INVALID", "Your sign-in is not valid. Please sign in again.")
        claims = _decode(token.strip())
        if claims.get("typ") != ACCESS_TYPE:
            raise _fail("TOKEN_INVALID", "Your sign-in is not valid. Please sign in again.")
        try:
            user_id, session_id = UUID(claims["sub"]), UUID(claims["sid"])
            auth_version = int(claims["av"])
        except (ValueError, TypeError):
            raise _fail(
                "TOKEN_INVALID", "Your sign-in is not valid. Please sign in again."
            ) from None

        user = User.objects.filter(pk=user_id).first()
        if user is None or not user.is_active or user.auth_version != auth_version:
            raise _fail("SESSION_REVOKED", "Your access was changed. Please sign in again.")

        session = AuthSession.objects.filter(pk=session_id, user_id=user_id).first()
        now = timezone.now()
        if session is None or session.revoked_at is not None or now >= session.absolute_expires_at:
            raise _fail("SESSION_EXPIRED", "Your session has ended. Please sign in again.")
        idle_limit = dt.timedelta(minutes=settings.SESSION_IDLE_MINUTES)
        if now - session.last_seen_at > idle_limit:
            raise _fail("SESSION_IDLE", "You were signed out after a period of inactivity.")

        background = request.META.get("HTTP_X_HRMS_BACKGROUND", "") in {"1", "true"}
        if not background and (
            now - session.last_seen_at > dt.timedelta(seconds=LAST_SEEN_THROTTLE_SECONDS)
        ):
            AuthSession.objects.filter(pk=session.pk).update(last_seen_at=now)
            session.last_seen_at = now

        return user, AccessAuth(
            session_id=session.id,
            session=session,
            expires_at=dt.datetime.fromtimestamp(claims["exp"], tz=dt.UTC),
        )


def optional_staff_user(request) -> User | None:
    """A valid bearer token's user, or None. Never raises, never required (CONTRACTS 12.5).

    Only the careers listing uses this, to show ``internal`` jobs to signed-in staff.
    """
    try:
        result = JWTAuthentication().authenticate(request)
    except Exception:  # noqa: BLE001 - any failure just means "anonymous"
        return None
    return result[0] if result else None
