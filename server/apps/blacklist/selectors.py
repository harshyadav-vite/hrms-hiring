"""Blacklist lookups (CONTRACTS 5.4)."""

from __future__ import annotations

from django.db.models import Q

from apps.blacklist.models import BlacklistEntry
from core.errors import ValidationFailed
from core.normalize import email_hash, phone_hash


def is_blocked(*, email: str | None = None, phone: str | None = None) -> bool:
    """True when an *active* entry matches the email or the phone, in **any** company (K01).

    The email is normalised first (K02: case, ``+tag``, Gmail dots), the phone to E.164 (K03:
    ``9876543210``, ``+91 98765 43210`` and ``09876543210`` are the same number). A phone that can't
    be read as a number matches nothing (validation of the phone is the caller's job).
    """
    query = Q(pk__in=[])
    if email and email.strip():
        query |= Q(email_hash=email_hash(email))
    if phone and phone.strip():
        try:
            query |= Q(phone_hash=phone_hash(phone))
        except ValidationFailed:
            pass
    return BlacklistEntry.objects.filter(query, removed_at__isnull=True).exists()
