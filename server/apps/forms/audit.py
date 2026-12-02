"""Coalescing of autosave events (U13 review L4, AS-147).

A builder autosaves about once a second while somebody types, which would bury the event log. A
draft save is recorded only if the same person has not already had one recorded for the same
record in the last ``WINDOW_SECONDS``. The first save of a session, every publish and every
template or checklist version is always recorded.
"""

from __future__ import annotations

import datetime as dt

from django.utils import timezone

from core.models import Event

WINDOW_SECONDS = 60


def recently_recorded(*, event_type: str, subject_id, actor) -> bool:
    since = timezone.now() - dt.timedelta(seconds=WINDOW_SECONDS)
    return Event.objects.filter(
        event_type=event_type,
        subject_id=subject_id,
        actor=actor if getattr(actor, "pk", None) else None,
        occurred_at__gte=since,
    ).exists()
