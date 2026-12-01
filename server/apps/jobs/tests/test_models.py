import pytest
from django.db import IntegrityError, connection, transaction

from apps.jobs.factories import JobPostFactory, JobReviewFactory
from apps.jobs.models import JobReview
from apps.requisitions.factories import CompanyFactory
from core.errors import StateNotAllowed

pytestmark = pytest.mark.django_db


def refused(job, **changes):
    for key, value in changes.items():
        setattr(job, key, value)
    with pytest.raises(IntegrityError), transaction.atomic():
        job.save()


def test_factory_job_has_approved_requisition_and_panel_of_two():
    job = JobPostFactory()
    assert job.requisition.state == "approved"
    assert job.panel.count() == 2
    assert job.state == "draft" and job.rounds == [{"no": 1, "name": "Interview"}]
    assert job.score_max == 10 and job.show_salary is False and job.one_application_per_email


def test_slug_is_unique_per_company_only():
    job = JobPostFactory(slug="audit-associate")
    with pytest.raises(IntegrityError), transaction.atomic():
        JobPostFactory(company=job.company, slug="audit-associate")
    JobPostFactory(company=CompanyFactory(), slug="audit-associate")  # another company is fine


def test_experience_months_are_0_to_11():
    refused(JobPostFactory(), exp_min_months=12)
    refused(JobPostFactory(), exp_max_years=5, exp_max_months=12)


def test_experience_upper_bound_needs_years_and_months_and_not_below_minimum():
    refused(JobPostFactory(), exp_max_years=3, exp_max_months=None)
    refused(JobPostFactory(exp_min_years=3, exp_min_months=6), exp_max_years=3, exp_max_months=5)
    refused(JobPostFactory(exp_min_years=3), exp_max_years=2, exp_max_months=11)
    JobPostFactory(exp_min_years=3, exp_min_months=6, exp_max_years=3, exp_max_months=6)
    JobPostFactory(exp_min_years=1, exp_max_years=None, exp_max_months=None)


def test_salary_range_is_ordered():
    refused(JobPostFactory(), salary_min=900000, salary_max=800000)


def test_openings_and_score_max_positive():
    refused(JobPostFactory(), openings=0)
    refused(JobPostFactory(), score_max=0)


def test_state_and_visibility_checked():
    refused(JobPostFactory(), state="weird")
    refused(JobPostFactory(), visibility="weird")


def test_a_published_or_paused_post_has_a_published_date():
    refused(JobPostFactory(), state="published", published_at=None)
    refused(JobPostFactory(), state="paused", published_at=None)
    assert JobPostFactory(state="published").published_at is not None


def test_job_review_is_append_only_in_orm():
    review = JobReviewFactory()
    review.comment = "changed"
    with pytest.raises(StateNotAllowed):
        review.save()
    with pytest.raises(StateNotAllowed):
        review.delete()
    with pytest.raises(StateNotAllowed):
        JobReview.objects.all().update(comment="x")
    with pytest.raises(StateNotAllowed):
        JobReview.objects.all().delete()


def test_job_review_is_append_only_in_the_database():
    review = JobReviewFactory()
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE jobs_jobreview SET comment = 'x' WHERE id = %s", [review.pk])
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("DELETE FROM jobs_jobreview WHERE id = %s", [review.pk])
    assert JobReview.objects.filter(pk=review.pk).exists()


def test_sent_back_review_needs_a_comment():
    with pytest.raises(IntegrityError), transaction.atomic():
        JobReviewFactory(action="sent_back", comment="")
    JobReviewFactory(action="sent_back", comment="Add the panel")
    with pytest.raises(IntegrityError), transaction.atomic():
        JobReviewFactory(action="nonsense")
