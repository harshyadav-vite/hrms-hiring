"""Login lockout (C03): 5 failures in 5 minutes lock the IP and the email for 15 minutes.

Both counters are updated on every failed attempt, **including for an email that has no account**,
so the response never reveals whether an account exists. A success clears only that email's
counter: it must not reset what the same IP did against other emails.

The numbers come from ``LOGIN_MAX_FAILS``, ``LOGIN_WINDOW_MINUTES`` and ``LOCKOUT_MINUTES``.
"""

from __future__ import annotations

import datetime as dt
import math

import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import LoginThrottle
from core.crypto import keyed_hash
from core.errors import RateLimited
from core.events import record_event

log = structlog.get_logger("hrms.accounts")

LOCKED_TEXT = "Too many failed sign-in attempts. Please wait {minutes} minutes and try again."


def _keys(ip: str | None, email: str) -> list[tuple[str, str]]:
    return [
        (LoginThrottle.SCOPE_IP, ip or "unknown"),
        (LoginThrottle.SCOPE_EMAIL, keyed_hash(email, purpose="email")),
    ]


def _locked_until(keys: list[tuple[str, str]]):
    now = timezone.now()
    until = None
    for scope, key in keys:
        locked = (
            LoginThrottle.objects.filter(scope=scope, key=key, locked_until__gt=now)
            .values_list("locked_until", flat=True)
            .first()
        )
        if locked and (until is None or locked > until):
            until = locked
    return until, now


def _raise_if_locked(keys: list[tuple[str, str]], text: str) -> None:
    until, now = _locked_until(keys)
    if until is None:
        return
    # ceil, not int()+1: on Windows' coarse clock the remainder can be exactly 900.0 → 901.
    seconds = max(1, math.ceil((until - now).total_seconds()))
    log.info("auth.login_refused_locked", retry_after=seconds)
    raise RateLimited(
        text.format(minutes=max(1, -(-seconds // 60))), code="LOGIN_LOCKED", retry_after=seconds
    )


def _count_failure(keys: list[tuple[str, str]], *, event_type: str, request=None) -> None:
    window = dt.timedelta(minutes=settings.LOGIN_WINDOW_MINUTES)
    lockout = dt.timedelta(minutes=settings.LOCKOUT_MINUTES)
    for scope, key in keys:
        now = timezone.now()
        newly_locked = False
        with transaction.atomic():
            row, _ = LoginThrottle.objects.select_for_update().get_or_create(
                scope=scope, key=key, defaults={"window_started_at": now}
            )
            if now - row.window_started_at > window:
                row.failures, row.window_started_at = 0, now
            row.failures += 1
            already_locked = row.locked_until is not None and row.locked_until > now
            if row.failures >= settings.LOGIN_MAX_FAILS and not already_locked:
                row.locked_until = now + lockout
                newly_locked = True
            row.save()
        if newly_locked:
            record_event(
                event_type=event_type,
                request=request,
                subject_type="accounts.loginthrottle",
                subject_id=row.pk,
                payload={"scope": scope, "minutes": settings.LOCKOUT_MINUTES},
            )


def check_not_locked(ip: str | None, email: str, *, request=None) -> None:
    """Raise 429 ``LOGIN_LOCKED`` while either the IP or the email is locked."""
    _raise_if_locked(_keys(ip, email), LOCKED_TEXT)


def record_failure(ip: str | None, email: str, *, request=None) -> None:
    _count_failure(_keys(ip, email), event_type="auth.login_locked", request=request)


def clear_email(email: str) -> None:
    """A good login ends the email's own failure run (not the IP's)."""
    LoginThrottle.objects.filter(
        scope=LoginThrottle.SCOPE_EMAIL, key=keyed_hash(email, purpose="email")
    ).update(failures=0, locked_until=None)


# --- wrong current password on "change password" (same policy, per user) ---

PASSWORD_LOCKED_TEXT = (
    "Too many wrong current passwords. Please wait {minutes} minutes and try again."
)


def _password_keys(user) -> list[tuple[str, str]]:
    return [(LoginThrottle.SCOPE_PASSWORD, str(user.pk))]


def check_password_change_not_locked(user) -> None:
    _raise_if_locked(_password_keys(user), PASSWORD_LOCKED_TEXT)


def record_password_change_failure(user, *, request=None) -> None:
    _count_failure(_password_keys(user), event_type="auth.password_change_locked", request=request)


def clear_password_change(user) -> None:
    LoginThrottle.objects.filter(scope=LoginThrottle.SCOPE_PASSWORD, key=str(user.pk)).update(
        failures=0, locked_until=None
    )
