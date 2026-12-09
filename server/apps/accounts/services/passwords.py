"""Password policy, change, forgot / reset and the administrator's reset (C03, C04, C08, AS-11).

Policy: at least 12 characters, not on the common-password list, not similar to the email or the
name. No forced rotation. Reset links are opaque random tokens stored only as a keyed hash, valid
30 minutes and once. Nothing here puts a password, token or link into an event or a log line.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import structlog
from django.conf import settings
from django.contrib.auth.password_validation import (
    CommonPasswordValidator,
    MinimumLengthValidator,
    UserAttributeSimilarityValidator,
    validate_password,
)
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import AuthSession, PasswordResetToken, User
from apps.accounts.services import devices, sessions, throttle
from core.crypto import keyed_hash, new_token, token_hash
from core.errors import StateNotAllowed, ValidationFailed
from core.events import record_event
from core.ratelimit import check_or_raise, client_ip

log = structlog.get_logger("hrms.accounts")

MIN_LENGTH = 12
MAX_LENGTH = 128
RESET_MINUTES = 30
POLICY_TEXT = "At least 12 characters, not a common password, and not like your email or name."
FORGOT_PER_EMAIL = 5  # per hour
FORGOT_PER_IP = 20  # per hour


def validate_new_password(password: str, user=None, *, field: str = "newPassword", **who) -> None:
    """Raise ``PASSWORD_WEAK`` with a field error naming what is wrong. ``user`` may be a real User
    or ``email=``/``full_name=`` for someone who does not exist yet."""
    subject = user or SimpleNamespace(
        email=who.get("email", ""), full_name=who.get("full_name", "")
    )
    validators = [
        MinimumLengthValidator(MIN_LENGTH),
        CommonPasswordValidator(),
        UserAttributeSimilarityValidator(
            user_attributes=("email", "full_name"), max_similarity=0.7
        ),
    ]
    try:
        if len(password) > MAX_LENGTH:
            raise DjangoValidationError(f"Use at most {MAX_LENGTH} characters.")
        validate_password(password, subject, password_validators=validators)
    except DjangoValidationError as exc:
        raise ValidationFailed(
            "That password does not meet the rules. " + POLICY_TEXT,
            code="PASSWORD_WEAK",
            field_errors={field: list(exc.messages)},
        ) from None


def expire_reset_links(user: User) -> int:
    """End every outstanding reset link of this user now. Call it in the same transaction as any
    change of password or email: a link mailed before the change must not still open the account."""
    return PasswordResetToken.objects.filter(user=user, used_at__isnull=True).update(
        expires_at=timezone.now()
    )


def _set_password(user: User, raw: str, *, must_change: bool) -> None:
    user.set_password(raw)
    user.must_change_password = must_change
    user.save(update_fields=["password", "must_change_password", "updated_at"])
    expire_reset_links(user)


# --- change (signed in) ---


def change_password(user: User, session: AuthSession, *, current: str, new: str, request) -> dict:
    """Needs the current password. Ends every *other* session; this one continues and gets a
    fresh access token. Clears ``must_change_password``."""
    throttle.check_password_change_not_locked(user)
    if not sessions.verify_password(user, current):
        throttle.record_password_change_failure(user, request=request)
        record_event(
            event_type="auth.password_change_failed",
            actor=user,
            subject=user,
            request=request,
            payload={"reason": "wrong_current_password"},
        )
        raise ValidationFailed(
            "Your current password is not correct.",
            code="PASSWORD_WRONG",
            field_errors={"currentPassword": ["Your current password is not correct."]},
        )
    throttle.clear_password_change(user)
    if new == current:
        raise ValidationFailed(
            "Choose a password you have not just used.",
            code="PASSWORD_WEAK",
            field_errors={"newPassword": ["The new password must be different."]},
        )
    validate_new_password(new, user)
    with transaction.atomic():
        _set_password(user, new, must_change=False)
        ended = (
            AuthSession.objects.filter(user=user, revoked_at__isnull=True)
            .exclude(pk=session.pk)
            .update(
                revoked_at=timezone.now(), revoke_reason="password_changed", grace_successor=None
            )
        )
        record_event(
            event_type="auth.password_changed",
            actor=user,
            subject=user,
            request=request,
            payload={"other_sessions_ended": ended},
        )
    return sessions.token_payload(user, session)


# --- forgot / reset (signed out) ---


def request_reset(email: str, request) -> None:
    """Always looks the same to the caller, and takes the same path whether or not the account
    exists: rate-limit per email and per IP, then queue the lookup and the mail for a worker, so
    neither the answer nor its timing shows whether the email has an account (L2)."""
    from apps.accounts.tasks import send_password_reset
    from core.jobs import enqueue_on_commit

    email = sessions.normalise_email(email)
    ip = client_ip(request)
    check_or_raise(
        f"forgot:email:{keyed_hash(email, purpose='email')}",
        limit=FORGOT_PER_EMAIL,
        window_seconds=3600,
    )
    check_or_raise(f"forgot:ip:{ip or 'unknown'}", limit=FORGOT_PER_IP, window_seconds=3600)
    enqueue_on_commit(send_password_reset, email=email, ip=ip)


def send_reset_link(email: str, ip: str | None) -> bool:
    """The worker side of "forgot password": make and mail a link if there is an active account.
    Returns whether a link was made. Safe to run twice (a newer link replaces older ones)."""
    user = User.objects.filter(
        email=sessions.normalise_email(email), status=User.STATUS_ACTIVE
    ).first()
    if user is None:
        return False
    raw = new_token()
    now = timezone.now()
    with transaction.atomic():
        expire_reset_links(user)  # a newer link replaces older ones
        PasswordResetToken.objects.create(
            user=user,
            token_hash=token_hash(raw),
            expires_at=now + dt.timedelta(minutes=RESET_MINUTES),
            requested_ip=ip,
        )
        record_event(
            event_type="auth.password_reset_requested",
            actor=user,
            subject=user,
            source="celery",
            payload={"requested_ip": ip},
        )
        link = f"{settings.PUBLIC_URL.rstrip('/')}/reset-password/{raw}"
        devices.send_staff_email(
            user,
            "staff_password_reset",
            {"reset_link": link, "minutes": str(RESET_MINUTES)},
        )
    return True


def reset_password(raw_token: str, new: str, request) -> None:
    """Use a reset link once. A weak password does not use the link up. Every session ends."""
    with transaction.atomic():
        row = (
            PasswordResetToken.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(token_hash=token_hash(raw_token or ""))
            .first()
        )
        now = timezone.now()
        if (
            row is None
            or row.used_at is not None
            or row.expires_at <= now
            or not row.user.is_active
        ):
            raise ValidationFailed(
                "This reset link is not valid any more. Ask for a new one.",
                code="RESET_TOKEN_INVALID",
            )
        user = row.user
        validate_new_password(new, user)
        _set_password(user, new, must_change=False)
        row.used_at = now
        row.save(update_fields=["used_at"])
        PasswordResetToken.objects.filter(user=user, used_at__isnull=True).update(expires_at=now)
        sessions.end_all_sessions(user, "password_reset")
        throttle.clear_email(user.email)
        record_event(
            event_type="auth.password_reset",
            actor=user,
            subject=user,
            request=request,
            payload={},
        )


# --- administrator ---


def admin_reset_password(target: User, temporary: str, *, actor: User, request) -> None:
    """The administrator sets a temporary password; the person must change it at next sign-in."""
    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=target.pk)
        if not locked.is_active:
            raise StateNotAllowed("This account is deactivated. Reactivate it first.")
        validate_new_password(temporary, locked, field="temporaryPassword")
        _set_password(locked, temporary, must_change=True)
        sessions.end_all_sessions(locked, "password_reset_by_admin")
        throttle.clear_email(locked.email)
        record_event(
            event_type="accounts.user.password_reset_by_admin",
            actor=actor,
            subject=locked,
            request=request,
            payload={},
        )
