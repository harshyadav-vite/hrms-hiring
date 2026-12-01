import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.candidates.factories import CandidateDeviceFactory, CandidateFactory, EmailOtpFactory
from core.normalize import email_hash

pytestmark = pytest.mark.django_db


def test_candidate_email_hash_is_unique_across_spellings():
    first = CandidateFactory(email="ravi.kumar@gmail.com")
    assert first.email_hash == email_hash("Ravi.Kumar+jobs@googlemail.com")
    with pytest.raises(IntegrityError), transaction.atomic():
        CandidateFactory(email="r.a.v.i.kumar@gmail.com")  # same person, same normalised hash


def test_whatsapp_opt_in_needs_a_time():
    with pytest.raises(IntegrityError), transaction.atomic():
        CandidateFactory(whatsapp_opt_in=True, whatsapp_opt_in_at=None)
    CandidateFactory(
        whatsapp_opt_in=True, whatsapp_opt_in_at=timezone.now(), whatsapp_opt_in_ip="1.2.3.4"
    )


def test_candidate_name_is_trimmed_as_typed():
    assert CandidateFactory(full_name="  Ravi  Kumar ").full_name == "Ravi  Kumar"


def test_otp_purpose_is_checked_and_defaults():
    otp = EmailOtpFactory()
    assert otp.attempts == 0 and otp.consumed_at is None
    with pytest.raises(IntegrityError), transaction.atomic():
        EmailOtpFactory(purpose="login")


def test_device_token_hash_is_unique():
    device = CandidateDeviceFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        CandidateDeviceFactory(token_hash=device.token_hash)
