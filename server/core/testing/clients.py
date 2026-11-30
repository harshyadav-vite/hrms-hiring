"""Test API clients: a real access token and session, and an automatic Idempotency-Key on writes."""

from __future__ import annotations

import datetime as dt
import uuid

from django.utils import timezone
from rest_framework.test import APIClient

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class IdempotentAPIClient(APIClient):
    """Adds a fresh ``Idempotency-Key`` to every write unless the test passes its own
    (``client.post(url, data, HTTP_IDEMPOTENCY_KEY="k")``) or ``auto_key`` is switched off."""

    auto_key = True

    def generic(
        self, method, path, data="", content_type="application/octet-stream", secure=False, **extra
    ):
        if self.auto_key and method.upper() in WRITE_METHODS:
            extra.setdefault("HTTP_IDEMPOTENCY_KEY", uuid.uuid4().hex)
        return super().generic(method, path, data, content_type, secure, **extra)


def new_session(user):
    from apps.accounts.models import AuthSession

    now = timezone.now()
    return AuthSession.objects.create(
        user=user,
        login_at=now,
        last_seen_at=now,
        absolute_expires_at=now + dt.timedelta(hours=12),
        ip="127.0.0.1",
        user_agent="pytest",
    )


def client_for(user, *, session=None) -> IdempotentAPIClient:
    """An API client signed in as ``user`` with a real AuthSession and access token."""
    from core.auth import issue_access_token

    session = session or new_session(user)
    token, _ = issue_access_token(user, session)
    client = IdempotentAPIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    client.user = user
    client.session_obj = session
    return client


def anonymous_client() -> IdempotentAPIClient:
    return IdempotentAPIClient()
