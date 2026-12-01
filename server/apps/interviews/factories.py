"""Factories for interviews, decisions and negotiated salary."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.applications.factories import ApplicationFactory
from apps.interviews.models import (
    Interview,
    InterviewBatch,
    InterviewDecision,
    NegotiatedSalary,
)
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import UserFactory


class InterviewBatchFactory(DjangoModelFactory):
    class Meta:
        model = InterviewBatch

    job_post = factory.SubFactory(JobPostFactory, state="published")
    round_no = 1
    date = factory.LazyFunction(lambda: dt.date.today() + dt.timedelta(days=5))
    mode = "in_person"
    venue = "Head office, 3rd floor"


class InterviewFactory(DjangoModelFactory):
    """A scheduled round-1 interview. The application is moved to stage ``interview``."""

    class Meta:
        model = Interview

    application = factory.SubFactory(ApplicationFactory, stage="interview")
    round_no = 1
    starts_at = factory.LazyFunction(lambda: timezone.now() + dt.timedelta(days=5))
    duration_minutes = 30
    mode = "in_person"
    venue = "Head office, 3rd floor"
    state = "scheduled"
    invited_at = factory.LazyFunction(timezone.now)


class InterviewDecisionFactory(DjangoModelFactory):
    class Meta:
        model = InterviewDecision
        skip_postgeneration_save = True

    interview = factory.SubFactory(InterviewFactory)
    round_no = factory.SelfAttribute("interview.round_no")
    decision = "qualified"
    score = Decimal("7.5")
    note = "Strong on audit procedure."
    decided_by = factory.SubFactory(UserFactory)

    @factory.post_generation
    def panel_present(self, create, extracted, **kwargs):
        if create:
            self.panel_present.set(extracted if extracted else [self.decided_by])


class NegotiatedSalaryFactory(DjangoModelFactory):
    class Meta:
        model = NegotiatedSalary

    application = factory.SelfAttribute("interview.application")
    interview = factory.SubFactory(InterviewFactory)
    amount_enc = "750000"
    basis = "per_annum"
    note_enc = "Includes travel allowance"
    forwarded_by = factory.SubFactory(UserFactory)
