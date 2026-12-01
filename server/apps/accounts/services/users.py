"""User lifecycle: deactivate, reactivate, the 90-day dormancy rule and the last-technical-admin
guard (C05, brief C3). Create / edit / company access are added in the users admin checkpoint.

Users and memberships are never deleted. Deactivating ends every session at once.
"""

from __future__ import annotations

import datetime as dt

import structlog
from django.db import transaction
from django.db.models.functions import Greatest
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.services import sessions
from core.base_models import check_unchanged
from core.errors import Conflict, DomainError, StateNotAllowed
from core.events import record_event

log = structlog.get_logger("hrms.accounts")

DORMANT_DAYS = 90
DORMANT_REASON = "No sign-in for 90 days"


def ensure_another_technical_admin(user: User) -> None:
    """Refuse to remove the last active technical admin (deactivate or demote). The rows are locked
    so two concurrent requests cannot each think the other admin remains."""
    others = (
        User.objects.select_for_update()
        .filter(is_technical_admin=True, status=User.STATUS_ACTIVE)
        .exclude(pk=user.pk)
        .values_list("pk", flat=True)
    )
    if not list(others):
        raise Conflict(
            "This is the last active technical admin. Make another one first.",
            code="LAST_TECHNICAL_ADMIN",
        )


def deactivate_user(
    target: User,
    *,
    reason: str,
    actor: User | None,
    request=None,
    source: str | None = None,
    expected_updated_at=None,
) -> User:
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=target.pk)
        check_unchanged(user, expected_updated_at)
        if not user.is_active:
            raise StateNotAllowed("This user is already deactivated.")
        if actor is not None and actor.pk == user.pk:
            raise StateNotAllowed("You cannot deactivate your own account.")
        if user.is_technical_admin:
            ensure_another_technical_admin(user)
        user.status = User.STATUS_INACTIVE
        user.deactivated_at = timezone.now()
        user.deactivated_by = actor
        user.deactivation_reason = reason
        user.updated_by = actor
        user.save(
            update_fields=[
                "status",
                "deactivated_at",
                "deactivated_by",
                "deactivation_reason",
                "updated_by",
                "updated_at",
            ]
        )
        sessions.end_all_sessions(user, "deactivated")
        record_event(
            event_type="accounts.user.deactivated",
            actor=actor,
            subject=user,
            request=request,
            source=source,
            payload={
                "reason": reason,
                "before": {"status": "active"},
                "after": {"status": "inactive"},
            },
        )
    return user


def reactivate_user(target: User, *, actor: User, request=None, expected_updated_at=None) -> User:
    """Bring a deactivated account back. The dormancy clock restarts from now."""
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=target.pk)
        check_unchanged(user, expected_updated_at)
        if user.is_active:
            raise StateNotAllowed("This user is already active.")
        user.status = User.STATUS_ACTIVE
        user.deactivated_at, user.deactivated_by, user.deactivation_reason = None, None, ""
        user.reactivated_at = timezone.now()
        user.updated_by = actor
        user.save(
            update_fields=[
                "status",
                "deactivated_at",
                "deactivated_by",
                "deactivation_reason",
                "reactivated_at",
                "updated_by",
                "updated_at",
            ]
        )
        record_event(
            event_type="accounts.user.reactivated",
            actor=actor,
            subject=user,
            request=request,
            payload={"before": {"status": "inactive"}, "after": {"status": "active"}},
        )
    return user


def deactivate_dormant_users(now: dt.datetime | None = None) -> dict:
    """Deactivate active, non-technical-admin users whose last sign-in (or creation, or
    reactivation) is more than 90 days ago. One event per user. Safe to run twice."""
    now = now or timezone.now()
    cutoff = now - dt.timedelta(days=DORMANT_DAYS)
    candidates = list(
        User.objects.filter(status=User.STATUS_ACTIVE, is_technical_admin=False)
        .annotate(last_activity=Greatest("created_at", "last_login_at", "reactivated_at"))
        .filter(last_activity__lt=cutoff)
    )
    done = 0
    for user in candidates:
        try:
            deactivate_user(user, reason=DORMANT_REASON, actor=None, source="celery")
            done += 1
        except DomainError:
            log.info("accounts.dormant_skipped", user_id=str(user.pk))
    return {"checked": len(candidates), "deactivated": done}
