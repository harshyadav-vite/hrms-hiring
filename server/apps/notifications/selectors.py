"""Read side of notifications, plus ``users_with_permission`` for choosing recipients."""

from __future__ import annotations

from uuid import UUID

from apps.accounts.models import CompanyMembership, User
from apps.notifications.models import Notification, NotificationPreference
from apps.notifications.types import NOTIFICATION_LABELS
from core.permissions import registry


def users_with_permission(company_id, key: str, *, job=None) -> list[UUID]:
    """Active users who hold ``key`` in the company: members with a role that grants it, plus the
    technical admins (who hold every key). For a panel key and a ``job``, the job's panel too."""
    roles = [role for role, keys in registry.ROLE_BUNDLES.items() if key in keys]
    ids: set[UUID] = set()
    if roles:
        ids |= set(
            CompanyMembership.objects.filter(
                company_id=company_id, status="active", user__status="active", roles__overlap=roles
            ).values_list("user_id", flat=True)
        )
    ids |= set(
        User.objects.filter(is_technical_admin=True, status="active").values_list("id", flat=True)
    )
    if job is not None and key in registry.PANEL_KEYS:
        ids |= set(job.panel.filter(status="active").values_list("id", flat=True))
    return sorted(ids)


def notification_payload(n: Notification) -> dict:
    return {
        "id": str(n.id),
        "company_slug": n.company.slug,
        "type": n.type,
        "title": n.title,
        "body": n.body,
        "link": n.link,
        "created_at": n.created_at,
        "read_at": n.read_at,
    }


def notifications_for(user, *, unread: bool = False):
    qs = Notification.objects.filter(user=user).select_related("company")
    return qs.filter(read_at__isnull=True) if unread else qs


def unread_count(user) -> int:
    return Notification.objects.filter(user=user, read_at__isnull=True).count()


def preferences_payload(user) -> dict:
    stored = dict(NotificationPreference.objects.filter(user=user).values_list("type", "email"))
    return {
        "preferences": [
            {"type": t, "label": label, "email": stored.get(t, True)}
            for t, label in NOTIFICATION_LABELS.items()
        ]
    }
