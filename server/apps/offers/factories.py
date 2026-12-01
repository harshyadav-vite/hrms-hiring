"""Factories for offers."""

from __future__ import annotations

import datetime as dt

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.applications.factories import ApplicationFactory
from apps.assessments.factories import make_document
from apps.offers.models import HiringRecord, OfferLetter, OfferPreview, OfferTemplate
from apps.requisitions.factories import CompanyFactory, UserFactory


class OfferTemplateFactory(DjangoModelFactory):
    class Meta:
        model = OfferTemplate

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"Offer template {n}")
    version = 1
    document = factory.LazyAttribute(lambda o: make_document(o.company, name="template.pdf"))
    merge_fields = factory.LazyFunction(lambda: ["candidate_name", "designation", "joining_date"])
    salary_check_passed = True


class OfferPreviewFactory(DjangoModelFactory):
    class Meta:
        model = OfferPreview

    application = factory.SubFactory(ApplicationFactory, stage="documents")
    template = factory.SubFactory(
        OfferTemplateFactory, company=factory.SelfAttribute("..application.company")
    )
    inputs = factory.LazyFunction(lambda: {"designation": "Audit Associate"})
    inputs_hash = factory.Sequence(lambda n: f"{n:064x}")
    pdf = factory.LazyAttribute(lambda o: make_document(o.application.company, name="preview.pdf"))


class OfferLetterFactory(DjangoModelFactory):
    class Meta:
        model = OfferLetter

    application = factory.SubFactory(ApplicationFactory, stage="offer")
    template = factory.SubFactory(
        OfferTemplateFactory, company=factory.SelfAttribute("..application.company")
    )
    reference_no = factory.Sequence(lambda n: f"TEST/HR/OL/2026-27/{n + 1:04d}")
    designation = "Audit Associate"
    joining_date = factory.LazyFunction(lambda: dt.date.today() + dt.timedelta(days=30))
    accept_by = factory.LazyFunction(lambda: dt.date.today() + dt.timedelta(days=7))
    pdf = factory.LazyAttribute(lambda o: make_document(o.application.company, name="letter.pdf"))
    released_by = factory.SubFactory(UserFactory)
    released_at = factory.LazyFunction(timezone.now)
    state = "released"


class HiringRecordFactory(DjangoModelFactory):
    class Meta:
        model = HiringRecord

    application = factory.SubFactory(ApplicationFactory, stage="hired")
    pdf = factory.LazyAttribute(lambda o: make_document(o.application.company, name="record.pdf"))
    generated_at = factory.LazyFunction(timezone.now)
