from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction

from apps.applications.factories import ApplicationFactory
from apps.assessments.factories import (
    AssessmentFactory,
    AssessmentFileFactory,
    AssessmentResultFactory,
)
from apps.assessments.models import AssessmentResult
from apps.jobs.factories import JobPostFactory
from core.errors import StateNotAllowed

pytestmark = pytest.mark.django_db


def test_assessment_version_unique_per_job_and_marks_valid():
    job = JobPostFactory()
    AssessmentFactory(job_post=job, version_no=1)
    AssessmentFactory(job_post=job, version_no=2)
    with pytest.raises(IntegrityError), transaction.atomic():
        AssessmentFactory(job_post=job, version_no=2)
    with pytest.raises(IntegrityError), transaction.atomic():
        AssessmentFactory(max_marks=Decimal("0"))
    with pytest.raises(IntegrityError), transaction.atomic():
        AssessmentFactory(max_marks=Decimal("50"), pass_marks=Decimal("60"))
    AssessmentFactory(pass_marks=None)


def test_file_kind_checked():
    AssessmentFileFactory(kind="answer_key")
    with pytest.raises(IntegrityError), transaction.atomic():
        AssessmentFileFactory(kind="solution")


def test_result_marks_non_negative_and_absent_has_no_marks():
    with pytest.raises(IntegrityError), transaction.atomic():
        AssessmentResultFactory(marks=Decimal("-1"))
    with pytest.raises(IntegrityError), transaction.atomic():
        AssessmentResultFactory(attended=False, marks=Decimal("10"))
    assert AssessmentResultFactory(attended=False, marks=None).marks is None


def test_correction_is_a_new_row_with_a_reason_and_only_one_chain():
    first = AssessmentResultFactory()
    with pytest.raises(IntegrityError), transaction.atomic():  # a second root = forked chain
        AssessmentResultFactory(application=first.application, assessment=first.assessment)
    with pytest.raises(IntegrityError), transaction.atomic():  # correction needs a reason
        AssessmentResultFactory(
            application=first.application, assessment=first.assessment, supersedes=first
        )
    second = AssessmentResultFactory(
        application=first.application,
        assessment=first.assessment,
        supersedes=first,
        marks=Decimal("40.0"),
        correction_reason="Added up wrongly",
    )
    with pytest.raises(IntegrityError), transaction.atomic():  # one successor only
        AssessmentResultFactory(
            application=first.application,
            assessment=first.assessment,
            supersedes=first,
            correction_reason="again",
        )
    assert AssessmentResult.objects.get(supersedes=first) == second


def test_result_is_append_only():
    result = AssessmentResultFactory()
    result.marks = Decimal("1.0")
    with pytest.raises(StateNotAllowed):
        result.save()
    with pytest.raises(StateNotAllowed):
        AssessmentResult.objects.all().delete()
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE assessments_assessmentresult SET marks = 1 WHERE id = %s", [result.pk])


# --- review fixes: marks within the maximum, corrections on the same candidate and test ---


def test_marks_cannot_exceed_the_maximum_marks_of_the_test():
    result = AssessmentResultFactory(marks=Decimal("50.0"))  # equal to max is fine
    assert result.marks == Decimal("50.0")
    with pytest.raises(IntegrityError), transaction.atomic():
        AssessmentResultFactory(marks=Decimal("50.1"))


def test_result_must_be_for_a_test_of_the_same_job():
    other_job_assessment = AssessmentFactory()
    app = AssessmentResultFactory().application
    with pytest.raises(IntegrityError), transaction.atomic():
        AssessmentResultFactory(application=app, assessment=other_job_assessment)


def test_a_correction_must_stay_on_the_same_application_and_assessment():
    first = AssessmentResultFactory()
    other_app = AssessmentResultFactory(
        application=ApplicationFactory(job_post=first.application.job_post),
        assessment=first.assessment,
    ).application
    with pytest.raises(IntegrityError), transaction.atomic():  # another candidate's row
        AssessmentResultFactory(
            application=other_app,
            assessment=first.assessment,
            supersedes=first,
            correction_reason="mix-up",
        )
    newer_version = AssessmentFactory(job_post=first.application.job_post, version_no=2)
    with pytest.raises(IntegrityError), transaction.atomic():  # another test version
        AssessmentResultFactory(
            application=first.application,
            assessment=newer_version,
            supersedes=first,
            correction_reason="new version",
        )
