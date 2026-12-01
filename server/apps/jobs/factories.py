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
    requisition = factory.SubFactory(RequisitionFactory, company=factory.SelfAttribute("..company"))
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


def build_scoping_world(company):
    """A company with two departments and jobs/applications that exercise every scoping rule.

    ``w.hm`` is a hiring manager of ``w.d1`` only. ``w.panel_user`` sits on ``w.jp`` (dept 2).
    Jobs: ``j1`` (dept 1), ``j2`` (dept 2), ``jn`` (dept 2, ``w.hm`` is the named hiring manager),
    ``jp`` (dept 2, panel = ``w.panel_user`` + one more). Applications: ``a1``/``a2``/``an`` on
    those jobs, and on ``jp``: ``ap_live`` (scheduled interview), ``ap_cancelled`` (only a cancelled
    interview), ``ap_none`` (no interview).
    """
    from types import SimpleNamespace

    from apps.applications.factories import ApplicationFactory
    from apps.interviews.factories import InterviewFactory
    from apps.requisitions.factories import DepartmentFactory

    w = SimpleNamespace(company=company)
    w.d1 = DepartmentFactory(company=company, code="D1")
    w.d2 = DepartmentFactory(company=company, code="D2")
    w.hr = member(company, ["hr_admin"])
    w.rec = member(company, ["recruiter"])
    w.hm = member(company, ["hiring_manager"], departments=[w.d1])
    w.panel_user = member(company, ["panel_member"])
    w.other_panelist = member(company, ["panel_member"])
    w.nobody = member(company, [])

    def job(dept, **kwargs):
        return JobPostFactory(
            company=company, state="published", requisition__department=dept, **kwargs
        )

    w.j1 = job(w.d1)
    w.j2 = job(w.d2)
    w.jn = job(w.d2, hiring_manager=w.hm)
    w.jp = job(w.d2, panel=[w.panel_user, w.other_panelist])
    w.a1 = ApplicationFactory(job_post=w.j1)
    w.a2 = ApplicationFactory(job_post=w.j2)
    w.an = ApplicationFactory(job_post=w.jn)
    w.ap_live = ApplicationFactory(job_post=w.jp, stage="interview")
    InterviewFactory(application=w.ap_live)
    w.ap_cancelled = ApplicationFactory(job_post=w.jp, stage="shortlisted")
    InterviewFactory(application=w.ap_cancelled, state="cancelled")
    w.ap_none = ApplicationFactory(job_post=w.jp)
    w.all_jobs = {w.j1, w.j2, w.jn, w.jp}
    w.all_apps = {w.a1, w.a2, w.an, w.ap_live, w.ap_cancelled, w.ap_none}
    return w
