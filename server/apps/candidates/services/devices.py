"""Ending a candidate's trust (U15 review L4)."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.candidates.models import CandidateDevice, EmailOtp
from core.events import record_event


def forget_devices(email_hash: str, *, request=None) -> int:
    """Forget every trusted device of this email and kill its unused codes; returns the number of
    devices removed. The blacklist screens (U19) call it when an entry is added, so a blocked
    person's browser stops opening status pages and skipping the code. Safe to call twice."""
    if not email_hash:
        return 0
    with transaction.atomic():
        removed, _ = CandidateDevice.objects.filter(email_hash=email_hash).delete()
        EmailOtp.objects.filter(email_hash=email_hash, consumed_at__isnull=True).update(
            consumed_at=timezone.now()
        )
        if removed:
            record_event(
                event_type="candidates.device.forgotten",
                payload={"devices": removed},
                request=request,
                source=None if request is not None else "system",
            )
    return removed
