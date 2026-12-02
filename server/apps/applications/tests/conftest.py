"""Shared world for the pipeline tests (U16)."""

from __future__ import annotations

import uuid

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Answer
from apps.forms.factories import application_schema, compensation_question, ensure_form_version
from apps.jobs.factories import JobPostFactory, build_scoping_world
from apps.requisitions.factories import RejectionReasonFactory, member

BASE = "/api/v1/c/vdtc"
SALARY = "Rs 9,50,000 per annum"


def add_answers(application, *, ctc=SALARY):
    """Email, phone, resume and one compensation answer, as a real submit would store them."""
    candidate = application.candidate
    for qid, value in (
        ("qfullname", candidate.full_name),
        ("qemail", candidate.email),
        ("qphone", candidate.phone),
        ("qresume", [{"documentId": str(uuid.uuid4()), "filename": "cv.pdf", "sizeBytes": 1234}]),
    ):
        row = Answer(application=application, question_id=qid)
        row.set_value(value, sensitive=False)
        row.save()
    row = Answer(application=application, question_id="qexpectedctc")
    row.set_value(ctc, sensitive=True)
    row.save()


@pytest.fixture
def w(company):
    """The scoping world with a form that has a compensation question, answers on ``a1`` and
    a rejection reason; ``w.hr_other`` is an HR admin of another company's world."""
    world = build_scoping_world(company)
    schema = application_schema([compensation_question()])
    for job in (world.j1, world.j2, world.jn, world.jp):
        ensure_form_version(job, schema=schema)
    add_answers(world.a1)
    world.reason = RejectionReasonFactory(company=company, label="Not enough experience")
    world.hr2 = member(company, ["hr_admin"])
    return world


@pytest.fixture
def foreign(other_company):
    job = JobPostFactory(company=other_company, state="published")
    return ApplicationFactory(job_post=job)
