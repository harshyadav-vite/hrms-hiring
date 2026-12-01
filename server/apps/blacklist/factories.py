"""Factories for blacklist entries."""

from __future__ import annotations

import factory
from factory.django import DjangoModelFactory

from apps.blacklist.models import BlacklistEntry
from apps.requisitions.factories import CompanyFactory, UserFactory
from core.masking import mask_email, mask_phone
from core.normalize import email_hash, phone_hash


class BlacklistEntryFactory(DjangoModelFactory):
    """An active entry for ``email=`` and/or ``phone=`` (plain values; hashes and masks are
    derived). With neither given, a unique email is used."""

    class Meta:
        model = BlacklistEntry
        exclude = ("email", "phone")

    email = factory.Sequence(lambda n: f"blocked{n}@example.test")
    phone = None
    email_hash = factory.LazyAttribute(lambda o: email_hash(o.email) if o.email else None)
    email_masked = factory.LazyAttribute(lambda o: mask_email(o.email) if o.email else "")
    phone_hash = factory.LazyAttribute(lambda o: phone_hash(o.phone) if o.phone else None)
    phone_masked = factory.LazyAttribute(lambda o: mask_phone(o.phone) if o.phone else "")
    reason = "misconduct"
    added_in_company = factory.SubFactory(CompanyFactory)
    added_by = factory.SubFactory(UserFactory)
