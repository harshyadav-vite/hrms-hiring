import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.blacklist.factories import BlacklistEntryFactory
from apps.blacklist.selectors import is_blocked
from apps.requisitions.factories import CompanyFactory, UserFactory

pytestmark = pytest.mark.django_db


def test_entry_needs_an_email_or_a_phone():
    with pytest.raises(IntegrityError), transaction.atomic():
        BlacklistEntryFactory(email=None, phone=None)
    assert BlacklistEntryFactory(email=None, phone="+919876543210").phone_hash
    assert BlacklistEntryFactory(email="x@example.test", phone=None).email_hash


def test_reason_checked_and_one_active_entry_per_identity():
    with pytest.raises(IntegrityError), transaction.atomic():
        BlacklistEntryFactory(reason="rude")
    BlacklistEntryFactory(email="dup@example.test", phone=None)
    with pytest.raises(IntegrityError), transaction.atomic():
        BlacklistEntryFactory(email="dup@example.test", phone=None)
    BlacklistEntryFactory(email=None, phone="+919876500001")
    with pytest.raises(IntegrityError), transaction.atomic():
        BlacklistEntryFactory(email="other@example.test", phone="+91 98765 00001")


def test_removal_needs_who_and_why_and_frees_the_identity():
    entry = BlacklistEntryFactory(email="gone@example.test", phone=None)
    entry.removed_at = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        entry.save()
    entry.removed_by = UserFactory()
    entry.remove_reason = "Added by mistake"
    entry.save()
    BlacklistEntryFactory(email="gone@example.test", phone=None)  # may be listed again


def test_is_blocked_matches_normalised_email_variants():
    BlacklistEntryFactory(email="ravi.kumar@gmail.com", phone=None)
    for variant in (
        "ravi.kumar@gmail.com",
        "Ravi.Kumar@Gmail.com",
        "ravikumar@gmail.com",  # gmail dots do not matter (K02)
        "r.a.v.i.k.u.m.a.r+jobs@gmail.com",  # +tag dropped
        "ravikumar@googlemail.com",
        "  ravikumar+x@GMAIL.COM ",
    ):
        assert is_blocked(email=variant), variant
    assert not is_blocked(email="ravi.kumar2@gmail.com")
    assert not is_blocked(email="ravikumar@yahoo.com")


def test_plus_tags_are_dropped_for_every_provider_but_dots_only_for_gmail():
    BlacklistEntryFactory(email="amit.shah@company.test", phone=None)
    assert is_blocked(email="amit.shah+hr@company.test")
    assert not is_blocked(email="amitshah@company.test")  # dots matter outside Gmail


def test_is_blocked_matches_phone_variants_k03():
    BlacklistEntryFactory(email=None, phone="+919876543210")
    for variant in ("+919876543210", "9876543210", "+91 98765 43210", "098765 43210"):
        assert is_blocked(phone=variant), variant
    assert not is_blocked(phone="9876543211")
    assert not is_blocked(phone="not a phone")  # unreadable numbers match nothing
    assert not is_blocked(phone="")


def test_either_identifier_blocks():
    BlacklistEntryFactory(email="both@example.test", phone="+919000000001")
    assert is_blocked(email="both@example.test", phone="+919999999999")
    assert is_blocked(email="someone@else.test", phone="9000000001")
    assert not is_blocked(email="someone@else.test", phone="9999999999")
    assert not is_blocked()
    assert not is_blocked(email="", phone=None)


def test_removed_entries_are_ignored():
    entry = BlacklistEntryFactory(email="back@example.test", phone="+919000000002")
    assert is_blocked(email="back@example.test")
    entry.removed_at = timezone.now()
    entry.removed_by = UserFactory()
    entry.remove_reason = "Appeal accepted"
    entry.save()
    assert not is_blocked(email="back@example.test")
    assert not is_blocked(phone="9000000002")


def test_entries_apply_across_companies():
    a, b = CompanyFactory(), CompanyFactory()
    BlacklistEntryFactory(email="all@example.test", phone=None, added_in_company=a)
    assert b.pk != a.pk and is_blocked(email="all@example.test")  # no company filter (K01)
