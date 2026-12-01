"""Hands ``notify`` to core (core may not import apps.notifications, ADR-U01-02)."""

from apps.notifications.services.notify import notify
from core.registries import notifier

notifier.register(notify)
