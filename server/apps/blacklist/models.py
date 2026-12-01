"""Blacklist (plan "Blacklist", K01-K03): email and phone, across all companies.

Only keyed hashes of the *normalised* email (K02) and E.164 phone (K03) are matched; the masked
copies are for display. ``is_blocked`` is in ``apps.blacklist.selectors``. Screens are U19.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.base_models import BaseModel

REASONS = ["misconduct", "fraudulent_documents", "no_show_twice", "other"]


class BlacklistEntry(BaseModel):
    """An entry is *active* while ``removed_at`` is NULL. Entries are never deleted: removal sets
    ``removed_at`` / ``removed_by`` / ``remove_reason``. ``added_by`` is ``created_by``'s twin kept
    explicit for the audit screens. pii: the hashes are derived; the masked values are
    display-only."""

    REASON_CHOICES = [
        ("misconduct", "Misconduct"),
        ("fraudulent_documents", "Fraudulent documents"),
        ("no_show_twice", "No-show twice"),
        ("other", "Other"),
    ]

    email_hash = models.CharField(max_length=64, null=True, blank=True)
    email_masked = models.CharField(max_length=254, blank=True, default="")
    phone_hash = models.CharField(max_length=64, null=True, blank=True)
    phone_masked = models.CharField(max_length=40, blank=True, default="")
    reason = models.CharField(max_length=24, choices=REASON_CHOICES)
    note = models.TextField(blank=True, default="")
    added_in_company = models.ForeignKey(
        "companies.Company", on_delete=models.RESTRICT, related_name="+"
    )  # shown for information; the entry applies to every company (K01)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name="+"
    )
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )
    remove_reason = models.TextField(blank=True, default="")

    class Meta:
        indexes = [
            models.Index(fields=["email_hash"], name="blacklist_email_hash"),
            models.Index(fields=["phone_hash"], name="blacklist_phone_hash"),
        ]
        constraints = [
            models.CheckConstraint(  # an entry must be able to match somebody
                condition=Q(email_hash__isnull=False) | Q(phone_hash__isnull=False),
                name="blacklist_has_email_or_phone",
            ),
            models.CheckConstraint(condition=Q(reason__in=REASONS), name="blacklist_reason_valid"),
            models.UniqueConstraint(  # one active entry per identity
                fields=["email_hash"],
                condition=Q(removed_at__isnull=True) & Q(email_hash__isnull=False),
                name="blacklist_one_active_per_email",
            ),
            models.UniqueConstraint(
                fields=["phone_hash"],
                condition=Q(removed_at__isnull=True) & Q(phone_hash__isnull=False),
                name="blacklist_one_active_per_phone",
            ),
            models.CheckConstraint(  # a removal says who and why
                condition=Q(removed_at__isnull=True)
                | (Q(removed_by__isnull=False) & ~Q(remove_reason="")),
                name="blacklist_removal_has_who_and_why",
            ),
        ]
