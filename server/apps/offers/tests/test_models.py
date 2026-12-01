import datetime as dt

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.offers.factories import (
    HiringRecordFactory,
    OfferLetterFactory,
    OfferPreviewFactory,
    OfferTemplateFactory,
)
from apps.offers.models import OfferLetter
from apps.requisitions.factories import CompanyFactory

pytestmark = pytest.mark.django_db


def test_template_version_unique_per_company_and_name():
    company = CompanyFactory()
    OfferTemplateFactory(company=company, name="Standard", version=1)
    OfferTemplateFactory(company=company, name="Standard", version=2)
    with pytest.raises(IntegrityError), transaction.atomic():
        OfferTemplateFactory(company=company, name="Standard", version=2)
    OfferTemplateFactory(company=CompanyFactory(), name="Standard", version=1)


def test_one_released_letter_per_application():
    app = ApplicationFactory(stage="offer")
    OfferLetterFactory(application=app)
    with pytest.raises(IntegrityError), transaction.atomic():
        OfferLetterFactory(application=app)
    OfferLetterFactory(application=app, state="withdrawn")  # closed letters do not block
    OfferLetterFactory(application=app, state="superseded")
    OfferLetterFactory()  # another application


def test_reference_no_is_unique():
    first = OfferLetterFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        OfferLetterFactory(reference_no=first.reference_no)


def test_accept_and_decline_need_a_response_record():
    with pytest.raises(IntegrityError), transaction.atomic():
        OfferLetterFactory(state="accepted", responded_at=None)
    with pytest.raises(IntegrityError), transaction.atomic():
        OfferLetterFactory(state="accepted", responded_at=timezone.now(), accepted_name="")
    with pytest.raises(IntegrityError), transaction.atomic():
        OfferLetterFactory(state="declined", responded_at=None)
    OfferLetterFactory(state="accepted", responded_at=timezone.now(), accepted_name="Ravi Kumar")
    with pytest.raises(IntegrityError), transaction.atomic():
        OfferLetterFactory(state="weird")


def test_released_letter_content_is_immutable_but_state_can_move():
    letter = OfferLetterFactory()
    letter.designation = "Partner"
    with pytest.raises(IntegrityError), transaction.atomic():
        letter.save()
    letter = OfferLetter.objects.get(pk=letter.pk)
    letter.accept_by = dt.date.today() + dt.timedelta(days=99)
    with pytest.raises(IntegrityError), transaction.atomic():
        letter.save()
    letter = OfferLetter.objects.get(pk=letter.pk)
    letter.state = "accepted"
    letter.responded_at = timezone.now()
    letter.accepted_name = "Ravi Kumar"
    letter.responded_ip = "10.0.0.1"
    letter.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        letter.delete()
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE offers_offerletter SET reference_no = 'X' WHERE id = %s", [letter.pk])


def test_supersedes_is_one_to_one():
    first = OfferLetterFactory(state="superseded")
    OfferLetterFactory(application=first.application, supersedes=first)
    with pytest.raises(IntegrityError), transaction.atomic():
        OfferLetterFactory(application=first.application, supersedes=first, state="withdrawn")


def test_preview_and_hiring_record():
    OfferPreviewFactory()
    record = HiringRecordFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        HiringRecordFactory(application=record.application)


# --- review fixes: the state only moves away from released; the response is frozen ---


def reload(letter):
    return OfferLetter.objects.get(pk=letter.pk)


@pytest.mark.parametrize("target", ["accepted", "declined", "withdrawn", "superseded"])
def test_a_released_letter_can_move_to_any_closed_state(target):
    letter = OfferLetterFactory()
    letter.state = target
    if target in ("accepted", "declined"):
        letter.responded_at = timezone.now()
        letter.accepted_name = "Ravi Kumar" if target == "accepted" else ""
    letter.save()
    assert reload(letter).state == target


@pytest.mark.parametrize("start", ["accepted", "declined", "withdrawn", "superseded"])
def test_a_letter_never_moves_back_to_released_or_sideways(start):
    letter = OfferLetterFactory(
        state=start, responded_at=timezone.now(), accepted_name="Ravi Kumar"
    )
    for target in ("released", "accepted", "declined", "withdrawn", "superseded"):
        if target == start:
            continue
        if start == "withdrawn" and target == "superseded":
            continue  # allowed: a withdrawn letter replaced by a revised one
        stale = reload(letter)
        stale.state = target
        with pytest.raises(IntegrityError), transaction.atomic():
            stale.save()
    assert reload(letter).state == start


def test_a_withdrawn_letter_may_become_superseded():
    letter = OfferLetterFactory(state="withdrawn")
    letter.state = "superseded"
    letter.save()
    assert reload(letter).state == "superseded"


def test_the_response_is_frozen_once_the_letter_is_no_longer_released():
    letter = OfferLetterFactory(
        state="accepted",
        responded_at=timezone.now(),
        responded_ip="10.0.0.1",
        accepted_name="Ravi Kumar",
    )
    for change in (
        {"accepted_name": "Someone Else"},
        {"responded_at": timezone.now() + dt.timedelta(days=1)},
        {"responded_ip": "10.0.0.2"},
        {"response_reason": "changed my mind"},
    ):
        stale = reload(letter)
        for key, value in change.items():
            setattr(stale, key, value)
        with pytest.raises(IntegrityError), transaction.atomic():
            stale.save()
    assert reload(letter).accepted_name == "Ravi Kumar"


def test_the_response_can_be_recorded_in_the_move_away_from_released():
    letter = OfferLetterFactory()
    letter.state = "declined"
    letter.responded_at = timezone.now()
    letter.responded_ip = "10.0.0.9"
    letter.response_reason = "Accepted another offer"
    letter.save()
    assert reload(letter).response_reason == "Accepted another offer"
