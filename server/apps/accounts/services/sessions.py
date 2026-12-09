"""Login, refresh, logout (CONTRACTS 4.7, 8.1; C02).

A session is one refresh-token family (``AuthSession``). The refresh token is an opaque random
string held only in the httpOnly ``hrms_rt`` cookie; the database keeps its keyed hash. Each refresh
rotates it and moves the old hash into ``rotated_hashes``: presenting a rotated hash again means the
token was copied, so the whole family is revoked (``TOKEN_REUSED``). ``absolute_expires_at`` is set
at login and never slides.

Grace window (BUG-U33-04): two refreshes carrying the same cookie can arrive together (two tabs
reloading, a retry after a slow response). Within ``REFRESH_GRACE_SECONDS`` of a rotation the one
immediately previous token is accepted once more, from the same device, and answered with the *same*
successor token (so the chain stays linear). The successor is kept encrypted (``grace_successor``,
Fernet) only until the grace use, the next rotation, or a revocation; the lookup hashes stay hashes.
Any older token, a second grace use, another device, or a use after the window is reuse as before.
"""

from __future__ import annotations

import datetime as dt

import structlog
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.models import AuthSession, CompanyMembership, User
from core.auth import issue_access_token
from core.crypto import new_token, token_hash
from core.errors import Forbidden, Unauthenticated, ValidationFailed
from core.events import record_event
from core.ratelimit import client_ip

log = structlog.get_logger("hrms.accounts")

COOKIE_NAME = "hrms_rt"
COOKIE_PATH = "/api/v1/auth"
ROTATED_KEEP = 200
NO_COMPANY_ACCESS_TEXT = "Your account has no company access yet. Contact the administrator."
INVALID_CREDENTIALS_TEXT = "The email or password is not correct."

_dummy_hash: str | None = None


def normalise_email(raw: str) -> str:
    return (raw or "").strip().lower()


def _burn_time() -> None:
    """Hash a throw-away password so an unknown email takes as long as a wrong password."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = make_password("not-a-real-password-for-timing")
    check_password("another-throw-away-value", _dummy_hash)


def verify_password(user: User | None, raw: str) -> bool:
    if user is None or not user.has_usable_password():
        _burn_time()
        return False
    return user.check_password(raw)


def has_company_access(user: User) -> bool:
    if user.is_technical_admin:
        return True
    return CompanyMembership.objects.filter(
        user=user, status="active", company__status="active"
    ).exists()


def user_agent_of(request) -> str:
    return (request.META.get("HTTP_USER_AGENT", "") or "")[:400]


def token_payload(user: User, session: AuthSession) -> dict:
    token, expires_at = issue_access_token(user, session)
    return {
        "access_token": token,
        "access_expires_at": expires_at,
        "must_change_password": user.must_change_password,
    }


def end_all_sessions(user: User, reason: str) -> None:
    """Every access token dies at once (auth_version) and every refresh family is revoked."""
    User.objects.filter(pk=user.pk).update(auth_version=F("auth_version") + 1)
    user.refresh_from_db(fields=["auth_version"])
    AuthSession.objects.filter(user=user, revoked_at__isnull=True).update(
        revoked_at=timezone.now(), revoke_reason=reason[:60], grace_successor=None
    )


def start_session(user: User, request, *, device: str, ip: str | None) -> tuple[AuthSession, str]:
    now = timezone.now()
    raw = new_token()
    session = AuthSession.objects.create(
        user=user,
        login_at=now,
        absolute_expires_at=now + dt.timedelta(hours=settings.SESSION_MAX_HOURS),
        last_seen_at=now,
        refresh_hash=token_hash(raw),
        ip=ip,
        user_agent=user_agent_of(request),
        device_hash=device,
    )
    return session, raw


def login(*, email: str, password: str, request) -> tuple[dict, AuthSession, str]:
    """Returns (token payload, session, raw refresh token). Raises ``INVALID_CREDENTIALS``
    (the same for an unknown email, a wrong password and a deactivated account) or
    ``NO_COMPANY_ACCESS`` (only after the password was right)."""
    from apps.accounts.services import devices, throttle

    ip = client_ip(request)
    email = normalise_email(email)
    throttle.check_not_locked(ip, email, request=request)

    user = User.objects.filter(email=email).first()
    password_ok = verify_password(user, password)
    if not password_ok or user is None or not user.is_active:
        throttle.record_failure(ip, email, request=request)
        record_event(
            event_type="auth.login_failed",
            actor=user if user is not None and user.is_active else None,
            subject_type="accounts.user",
            subject_id=user.pk if user is not None else None,
            request=request,
            payload={"reason": "invalid_credentials"},
        )
        raise ValidationFailed(INVALID_CREDENTIALS_TEXT, code="INVALID_CREDENTIALS")

    if not has_company_access(user):
        record_event(
            event_type="auth.login_failed",
            actor=user,
            subject=user,
            request=request,
            payload={"reason": "no_company_access"},
        )
        raise Forbidden(NO_COMPANY_ACCESS_TEXT, code="NO_COMPANY_ACCESS")

    device = devices.device_hash(user_agent_of(request), ip)
    new_device = devices.is_new_device(user, device)
    with transaction.atomic():
        session, raw = start_session(user, request, device=device, ip=ip)
        User.objects.filter(pk=user.pk).update(last_login_at=session.login_at, last_login_ip=ip)
        user.last_login_at, user.last_login_ip = session.login_at, ip
        throttle.clear_email(email)
        record_event(
            event_type="auth.login",
            actor=user,
            subject=user,
            request=request,
            payload={"session": str(session.id), "new_device": new_device},
        )
        if new_device:
            devices.notify_new_device(user, session, request)
    return token_payload(user, session), session, raw


class _RefreshFailure(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


def _locate(raw: str):
    """(session, was_rotated, hash) for a presented refresh token, row-locked."""
    hashed = token_hash(raw)
    qs = AuthSession.objects.select_related("user").select_for_update(of=("self",))
    session = qs.filter(refresh_hash=hashed).first()
    if session is not None:
        return session, False, hashed
    session = qs.filter(rotated_hashes__contains=[hashed]).first()
    return session, session is not None, hashed


def _grace_applies(session: AuthSession, hashed: str, now: dt.datetime, same_device: bool) -> bool:
    """True when ``hashed`` is the token rotated away last, inside the window, grace unspent."""
    window = int(getattr(settings, "REFRESH_GRACE_SECONDS", 0) or 0)
    if window <= 0 or not same_device or session.revoked_at is not None:
        return False
    if session.grace_used_at is not None or not session.grace_successor:
        return False
    if session.rotated_at is None or not session.rotated_hashes:
        return False
    if session.rotated_hashes[-1] != hashed:
        return False  # two or more rotations back: never graced
    return now - session.rotated_at <= dt.timedelta(seconds=window)


def refresh(raw: str | None, request) -> tuple[dict, AuthSession, str]:
    """Rotate the refresh token. A rotated token shown again revokes the whole family."""
    if not raw:
        raise Unauthenticated("Please sign in again.", code="REFRESH_INVALID")
    failure: _RefreshFailure | None = None
    result: tuple[dict, AuthSession, str] | None = None
    from apps.accounts.services import devices

    with transaction.atomic():
        session, rotated, hashed = _locate(raw)
        now = timezone.now()  # after the row lock: a waiting request must see the time it got in
        same_device = session is not None and (
            devices.device_hash(user_agent_of(request), client_ip(request)) == session.device_hash
        )
        if session is None:
            failure = _RefreshFailure("REFRESH_INVALID", "Please sign in again.")
        elif rotated and not _grace_applies(session, hashed, now, same_device):
            if session.revoked_at is None:
                session.revoked_at, session.revoke_reason = now, "token_reused"
                session.grace_successor = None
                session.save(update_fields=["revoked_at", "revoke_reason", "grace_successor"])
                record_event(
                    event_type="auth.token_reused",
                    actor=session.user,
                    subject=session.user,
                    request=request,
                    payload={"session": str(session.id), "same_device": same_device},
                )
            failure = _RefreshFailure(
                "TOKEN_REUSED", "Your sign-in was used from somewhere else. Please sign in again."
            )
        elif session.revoked_at is not None:
            code = "TOKEN_REUSED" if session.revoke_reason == "token_reused" else "REFRESH_INVALID"
            failure = _RefreshFailure(code, "Please sign in again.")
        elif not session.user.is_active:
            failure = _RefreshFailure("SESSION_REVOKED", "Your access was changed. Sign in again.")
        elif now >= session.absolute_expires_at:
            failure = _RefreshFailure("SESSION_EXPIRED", "Your session has ended. Sign in again.")
        elif now - session.last_seen_at > dt.timedelta(minutes=settings.SESSION_IDLE_MINUTES):
            failure = _RefreshFailure(
                "SESSION_IDLE", "You were signed out after a period of inactivity."
            )
        elif rotated:  # grace: the same successor again, no new rotation
            new_raw = session.grace_successor or ""
            if token_hash(new_raw) != session.refresh_hash:  # chain moved on; never re-issue
                failure = _RefreshFailure("REFRESH_INVALID", "Please sign in again.")
            else:
                session.grace_used_at, session.grace_successor = now, None
                session.save(update_fields=["grace_used_at", "grace_successor"])
                record_event(
                    event_type="auth.refresh.grace_used",
                    actor=session.user,
                    subject=session.user,
                    request=request,
                    payload={"session": str(session.id), "same_device": True},
                )
                result = (token_payload(session.user, session), session, new_raw)
        else:
            new_raw = new_token()
            session.rotated_at = now
            session.grace_used_at = None
            session.grace_successor = new_raw
            session.rotated_hashes = [*session.rotated_hashes, hashed][-ROTATED_KEEP:]
            session.refresh_hash = token_hash(new_raw)
            fields = [
                "rotated_hashes",
                "refresh_hash",
                "rotated_at",
                "grace_used_at",
                "grace_successor",
            ]
            if request.META.get("HTTP_X_HRMS_BACKGROUND", "") not in {"1", "true"}:
                session.last_seen_at = now
                fields.append("last_seen_at")
            session.save(update_fields=fields)
            record_event(
                event_type="auth.token_refreshed",
                actor=session.user,
                subject=session.user,
                request=request,
                payload={"session": str(session.id)},
            )
            result = (token_payload(session.user, session), session, new_raw)
    if failure is not None:
        raise Unauthenticated(failure.detail, code=failure.code)
    assert result is not None
    return result


def logout(raw: str | None, request) -> None:
    """Revoke the family of this cookie. Never fails (no cookie, unknown or spent is fine)."""
    if not raw:
        return
    with transaction.atomic():
        session, _rotated, _hashed = _locate(raw)
        if session is None or session.revoked_at is not None:
            return
        session.revoked_at, session.revoke_reason = timezone.now(), "logout"
        session.grace_successor = None
        session.save(update_fields=["revoked_at", "revoke_reason", "grace_successor"])
        record_event(
            event_type="auth.logout",
            actor=session.user,
            subject=session.user,
            request=request,
            payload={"session": str(session.id)},
        )
