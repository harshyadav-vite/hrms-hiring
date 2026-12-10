"""The ``full_pipeline`` builder (CONTRACTS 12.2): a job with everything attached and an
application at a chosen stage. Built straight from factories, so states are consistent but no
``move_stage`` ran. Tests use it through the ``full_pipeline`` fixture (registered by the root
``conftest.py``; defined in ``apps.applications.factories``).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from django.utils import timezone

STAGE_CHOICES = (
    "applied",
    "screening",
    "shortlisted",
    "custom",
    "interview",
    "documents",
    "offer",
    "hired",
    "rejected",
    "withdrawn",
    "offer_declined",
)


def build_full_pipeline(stage: str = "applied", *, company=None, job=None, panel_size: int = 2):
    """Everything a domain test needs, with the application at ``stage``.

    Returns a namespace ``p`` with: ``company``, ``department``, ``job`` (published; form with a
    used version, test set, document checklist, offer template, panel of ``panel_size``),
    ``form_version``, ``assessment``, ``checklist``, ``offer_template``, ``candidate``,
    ``application``, the staff users ``hr``, ``recruiter``, ``hiring_manager``, ``panel`` (list),
    ``ctx(user)`` (a ``CompanyContext``) and the records the stage implies: ``interview``,
    ``assessment_result`` (interview and later), ``decision`` (documents and later),
    ``document_request`` with submissions (documents: sent; later: verified), ``offer_letter``
    (offer: released, hired: accepted, offer_declined: declined) and ``hiring_record`` (hired).
    ``stage="custom"`` uses a fresh custom sub-stage (``p.custom_stage``); ``rejected`` was in
    ``screening``.

    Pass ``job=`` (the ``p.job`` of an earlier call) to put several applications on one job: the
    job's records are reused and ``hr`` / ``recruiter`` / ``hiring_manager`` come from the job.
    """
    from apps.applications.factories import ApplicationFactory
    from apps.assessments.factories import AssessmentFactory, AssessmentResultFactory
    from apps.documents.factories import (
        DocumentChecklistFactory,
        DocumentRequestFactory,
        DocumentSubmissionFactory,
    )
    from apps.forms.factories import ensure_form_version
    from apps.interviews.factories import InterviewDecisionFactory, InterviewFactory
    from apps.jobs.factories import JobPostFactory
    from apps.offers.factories import HiringRecordFactory, OfferLetterFactory, OfferTemplateFactory
    from apps.offers.models import OfferTemplate
    from apps.requisitions.factories import CompanyFactory, DepartmentFactory, member
    from apps.stages.factories import PipelineStageFactory
    from core.tenancy import build_context

    if stage not in STAGE_CHOICES:
        raise ValueError(f"stage must be one of {STAGE_CHOICES}")
    p = SimpleNamespace()
    if job is None:
        p.company = company or CompanyFactory()
        p.department = DepartmentFactory(company=p.company)
        p.hr = member(p.company, ["hr_admin"])
        p.recruiter = member(p.company, ["recruiter"])
        p.hiring_manager = member(p.company, ["hiring_manager"], departments=[p.department])
        p.panel = [member(p.company, ["panel_member"]) for _ in range(panel_size)]
        p.job = JobPostFactory(
            company=p.company,
            state="published",
            requisition__department=p.department,
            hiring_manager=p.hiring_manager,
            panel=p.panel,
            recruiters=[p.recruiter],
            created_by=p.recruiter,
        )
        p.form_version = ensure_form_version(p.job)
        p.assessment = AssessmentFactory(job_post=p.job)
        p.checklist = DocumentChecklistFactory(job_post=p.job)
        p.offer_template = OfferTemplateFactory(company=p.company)
    else:
        p.job = job
        p.company = job.company
        p.department = job.department
        p.form_version = ensure_form_version(job)
        p.assessment = job.assessments.order_by("version_no").first()
        p.checklist = job.checklists.order_by("version_no").first()
        p.offer_template = OfferTemplate.objects.filter(company=p.company).first()
        p.panel = list(job.panel.all())
        p.hiring_manager = job.hiring_manager
        p.recruiter = job.recruiters.first()
        p.hr = None
    p.ctx = lambda user: build_context(user, p.company)  # noqa: E731
    manager = p.hiring_manager

    key = stage
    p.custom_stage = None
    if stage == "custom":
        p.custom_stage = PipelineStageFactory(company=p.company)
        key = f"custom:{p.custom_stage.pk}"
    p.application = ApplicationFactory(job_post=p.job, stage=key, form_version=p.form_version)
    p.candidate = p.application.candidate
    app = p.application
    p.interview = p.decision = p.assessment_result = None
    p.document_request = p.offer_letter = p.hiring_record = None

    if stage in ("interview", "documents", "offer", "hired", "offer_declined"):
        p.interview = InterviewFactory(application=app, state="completed")
        p.assessment_result = AssessmentResultFactory(
            application=app, assessment=p.assessment, marks=Decimal("35.0"), entered_by=manager
        )
    if stage in ("documents", "offer", "hired", "offer_declined"):
        p.decision = InterviewDecisionFactory(
            interview=p.interview,
            decision="qualified",
            score=Decimal("8.0"),
            decided_by=p.panel[0],
            panel_present=p.panel,
        )
        verified = stage != "documents"
        p.document_request = DocumentRequestFactory(
            application=app,
            snapshot=p.checklist.schema,
            state="verified" if verified else "sent",
            verified_at=timezone.now() if verified else None,
            requested_by=manager,
        )
        for item_id in ("qpancard", "qbirthdate"):
            DocumentSubmissionFactory(
                request=p.document_request,
                item_id=item_id,
                state="verified" if verified else "waiting",
                verified_at=timezone.now() if verified else None,
                verified_by=manager if verified else None,
            )
    if stage in ("offer", "hired", "offer_declined"):
        state = {"offer": "released", "hired": "accepted", "offer_declined": "declined"}[stage]
        extra = {}
        if state != "released":
            extra = {"responded_at": timezone.now(), "responded_ip": "203.0.113.9"}
        if state == "accepted":
            extra["accepted_name"] = p.candidate.full_name
        p.offer_letter = OfferLetterFactory(
            application=app,
            template=p.offer_template,
            state=state,
            accept_by=dt.date.today() + dt.timedelta(days=7),
            released_by=manager,
            **extra,
        )
    if stage == "hired":
        p.hiring_record = HiringRecordFactory(application=app)
        p.job.hired_count += 1
        p.job.save(update_fields=["hired_count", "updated_at"])
    return p


def build_every_stage(*, company=None) -> SimpleNamespace:
    """One job with one application at each of ``STAGE_CHOICES``.

    ``result.by_stage[stage]`` is the ``build_full_pipeline`` namespace of that application; all
    share ``result.job`` (``result.first`` is the first namespace and holds the staff users).
    """
    first = build_full_pipeline(STAGE_CHOICES[0], company=company)
    by_stage = {STAGE_CHOICES[0]: first}
    for stage in STAGE_CHOICES[1:]:
        by_stage[stage] = build_full_pipeline(stage, job=first.job)
    return SimpleNamespace(company=first.company, job=first.job, first=first, by_stage=by_stage)
