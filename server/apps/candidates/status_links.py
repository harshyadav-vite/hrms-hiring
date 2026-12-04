"""The candidate's status link, for every email that carries it (confirmation, interviews,
documents, offer). One link per application: its raw token is kept Fernet-encrypted beside the
lookup hash, so a later email shows the **same** link and nothing is rotated by routine mail.

* ``status_link_for(application)`` returns ``<PUBLIC_URL>/status/<token>`` (AS-21); it creates the
  token only when the application has none stored yet (rows made before this existed).
* ``rotate_status_link(application, reason=...)`` is only for a lost link or a security reason: the
  old link stops working and an event is written. The token is never logged or put in an event.

Opening a link still needs the trusted-device cookie or an OTP (CONTRACTS 6.5), so the link alone
grants nothing.
"""

from __future__ import annotations

from django.conf import settings
from django.db import transaction

from apps.applications import kernel as application_kernel
from apps.applications.models import Application
from core.events import record_event


def build_status_url(raw_token: str) -> str:
    return f"{settings.PUBLIC_URL.rstrip('/')}/status/{raw_token}"


def status_link_for(application: Application) -> str:
    """The status link of ``application`` (same value every time)."""
    with transaction.atomic():
        row = Application.objects.select_for_update().get(pk=application.pk)
        raw = row.status_token_enc
        if not raw:
            raw = application_kernel.rotate_status_token(row)
            application.status_token_hash = row.status_token_hash
        application.status_token_enc = raw
        return build_status_url(raw)


def rotate_status_link(application: Application, *, reason: str, actor=None, request=None) -> str:
    """Issue a new link and kill the old one. Returns the new link."""
    with transaction.atomic():
        raw = application_kernel.rotate_status_token(application)
        application.status_token_enc = raw
        record_event(
            event_type="candidates.status_link.rotated",
            actor=actor,
            company=application.company,
            subject=application,
            payload={"reason": (reason or "")[:200]},
            request=request,
            source=None if request is not None else "system",
        )
        return build_status_url(raw)
