"""Factories for candidates, OTPs and devices."""

from __future__ import annotations

import datetime as dt

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.candidates.models import Candidate, CandidateDevice, EmailOtp
from core.crypto import keyed_hash, new_token, token_hash
from core.normalize import email_hash, phone_hash


class CandidateFactory(DjangoModelFactory):
    class Meta:
        model = Candidate

    full_name = factory.Sequence(lambda n: f"Candidate {n}")
    email = factory.Sequence(lambda n: f"candidate{n}@example.test")
    phone = factory.Sequence(lambda n: f"+9198{n % 100000000:08d}")
    email_hash = factory.LazyAttribute(lambda o: email_hash(o.email))
    phone_hash = factory.LazyAttribute(lambda o: phone_hash(o.phone) if o.phone else "")
    email_verified_at = factory.LazyFunction(timezone.now)


class EmailOtpFactory(DjangoModelFactory):
    class Meta:
        model = EmailOtp

    email_hash = factory.Sequence(lambda n: email_hash(f"otp{n}@example.test"))
    purpose = "apply"
    code_hash = factory.LazyFunction(lambda: keyed_hash("123456", purpose="otp"))
    expires_at = factory.LazyFunction(lambda: timezone.now() + dt.timedelta(minutes=10))


class CandidateDeviceFactory(DjangoModelFactory):
    class Meta:
        model = CandidateDevice

    email_hash = factory.Sequence(lambda n: email_hash(f"device{n}@example.test"))
    token_hash = factory.LazyFunction(lambda: token_hash(new_token()))
    expires_at = factory.LazyFunction(lambda: timezone.now() + dt.timedelta(days=30))
