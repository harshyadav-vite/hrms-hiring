import pytest
from django.db import IntegrityError, transaction

from apps.requisitions.factories import RequisitionFactory
from apps.requisitions.models import Requisition

pytestmark = pytest.mark.django_db


def refused(**changes):
    req = RequisitionFactory()
    for key, value in changes.items():
        setattr(req, key, value)
    with pytest.raises(IntegrityError), transaction.atomic():
        req.save()


def test_factory_builds_an_approved_requisition():
    req = RequisitionFactory()
    assert req.state == "approved" and req.number.startswith("REQ-")


def test_budget_min_must_not_exceed_max():
    refused(budget_min=700000, budget_max=600000)


def test_budget_may_be_partial_while_drafting():
    RequisitionFactory(state="draft", number=None, budget_min=None, budget_max=500000)


def test_replacement_needs_replacing_whom():
    refused(reason="replacement", replacing_whom="")
    req = RequisitionFactory(reason="replacement", replacing_whom="A. Sharma")
    assert req.replacing_whom == "A. Sharma"


def test_openings_must_be_positive():
    refused(openings=0)


def test_state_and_reason_values_are_checked():
    refused(state="weird")
    refused(reason="weird")


def test_number_is_unique():
    first = RequisitionFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        RequisitionFactory(number=first.number)


def test_number_is_null_only_in_draft():
    RequisitionFactory(state="draft", number=None)
    RequisitionFactory(state="draft", number=None)  # several drafts may have no number
    with pytest.raises(IntegrityError), transaction.atomic():
        RequisitionFactory(state="submitted", number=None)


def test_decision_needs_a_decider():
    refused(decided_by=None)


def test_requisitions_are_filtered_by_company():
    req = RequisitionFactory()
    RequisitionFactory()
    assert Requisition.objects.filter(company=req.company).count() == 1
