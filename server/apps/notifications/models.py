"""In-app notifications and per-user email preferences (CONTRACTS section 4.17)."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.base_models import BaseModel


class Notification(BaseModel):
    company = models.ForeignKey(
        "companies.Company", on_delete=models.RESTRICT, related_name="notifications"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    type = models.CharField(max_length=60)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True, default="")
    link = models.CharField(max_length=300, blank=True, default="")
    read_at = models.DateTimeField(null=True, blank=True)
    dedupe_key = models.CharField(max_length=200, null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["user", "read_at", "-created_at"], name="notification_user_unread"
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "dedupe_key"],
                condition=Q(dedupe_key__isnull=False),
                name="notification_unique_dedupe",
            ),
        ]


class NotificationPreference(BaseModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_preferences"
    )
    type = models.CharField(max_length=60)
    email = models.BooleanField(default=True)  # AS-30: on unless switched off

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "type"], name="notificationpref_unique_user_type"
            ),
        ]
