"""Factories for job posts (see ``apps.requisitions.factories`` for company, user, etc.)."""

from __future__ import annotations

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.jobs.models import JobPost, JobReview
from apps.requisitions.factories import (
    CompanyFactory,
    EmploymentTypeFactory,
    RequisitionFactory,
    UserFactory,
    member,
)


class JobPostFactory(DjangoModelFactory):
    """A draft job post with an approved requisition and a panel of two company members.

    ``JobPostFactory(state="published")`` fills ``published_at``. ``panel=[...]`` overrides the
    panel; ``recruiters=[...]`` and ``locations=[...]`` fill those relations.
    """

    class Meta:
        model = JobPost
        skip_postgeneration_save = True

    class Params:
        panel_size = 2

    company = factory.SubFactory(CompanyFactory)
    requisition = factory.SubFactory(
        RequisitionFactory, company=factory.SelfAttribute("..company")
    )
    department = factory.SelfAttribute("requisition.department")
    employment_type = factory.SubFactory(
        EmploymentTypeFactory, company=factory.SelfAttribute("..company")
    )
    title = factory.Sequence(lambda n: f"Audit Associate {n}")
    slug = factory.Sequence(lambda n: f"audit-associate-{n}")
    openings = 2
    description = "Join the audit team."
    created_by = factory.SubFactory(UserFactory)
    state = "draft"
    published_at = factory.LazyAttribute(
        lambda o: timezone.now() if o.state in ("published", "paused", "closed") else None
    )

    @factory.post_generation
    def panel(self, create, extracted, **kwargs):
        if not create:
            return
        if extracted is None:
            extracted = [member(self.company, ["panel_member"]) for _ in range(2)]
        self.panel.set(extracted)

    @factory.post_generation
    def recruiters(self, create, extracted, **kwargs):
        if create and extracted:
            self.recruiters.set(extracted)

    @factory.post_generation
    def locations(self, create, extracted, **kwargs):
        if create and extracted:
            self.locations.set(extracted)


class JobReviewFactory(DjangoModelFactory):
    class Meta:
        model = JobReview

    job_post = factory.SubFactory(JobPostFactory)
    action = "submitted"
    actor = factory.SubFactory(UserFactory)
