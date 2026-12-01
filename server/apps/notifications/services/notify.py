"""Create in-app notifications and (by preference) the matching email (CONTRACTS section 4.17).

    from apps.notifications.services.notify import notify
    notify(company_id=..., user_ids=[...], type="job.awaiting_review", title="...",
           link="/c/vdtc/jobs/<id>")

The email is the ``staff_notification`` type, sent from the company's default sender (AS-22);
preferences default to on (AS-30, J08: staff emails are immediate, each user can switch them off).
"""

from __future__ import annotations

from collections.abc import Iterable

from django.conf import settings
from django.db import IntegrityError, transaction

from apps.accounts.models import User
from apps.notifications.models import Notification, NotificationPreference
from apps.notifications.types import NOTIFICATION_TYPES
from core.messaging import send_email


def _absolute(link: str) -> str:
    if not link or link.startswith(("http://", "https://")):
        return link
    return f"{settings.PUBLIC_URL.rstrip('/')}/{link.lstrip('/')}"


def notify(
    *,
    company_id,
    user_ids: Iterable,
    type: str,  # noqa: A002 - the contract's parameter name
    title: str,
    body: str = "",
    link: str = "",
    actor=None,
    dedupe_key: str | None = None,
) -> int:
    """Returns the number of notifications created (a repeated ``dedupe_key`` creates none)."""
    if type not in NOTIFICATION_TYPES:
        raise ValueError(f"Unknown notification type '{type}'")
    ids = list(dict.fromkeys(user_ids))
    users = {u.id: u for u in User.objects.filter(pk__in=ids, status="active")}
    off = set(
        NotificationPreference.objects.filter(
            user_id__in=users, type=type, email=False
        ).values_list("user_id", flat=True)
    )
    created = 0
    for user_id in ids:
        user = users.get(user_id)
        if user is None:
            continue
        try:
            with transaction.atomic():
                note = Notification.objects.create(
                    company_id=company_id,
                    user=user,
                    type=type,
                    title=title[:200],
                    body=body,
                    link=link[:300],
                    dedupe_key=dedupe_key,
                    created_by=actor if getattr(actor, "pk", None) else None,
                )
        except IntegrityError:
            continue  # same dedupe_key for this user: already told
        created += 1
        if user_id not in off:
            send_email(
                company_id=company_id,
                email_type="staff_notification",
                to=[user.email],
                context={"title": title, "body": body, "link": _absolute(link)},
                recipient_user_id=user.id,
                dedupe_key=f"notification:{note.id}",
            )
    return created
