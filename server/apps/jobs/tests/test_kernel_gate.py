"""FOLLOWUPS U06 re-check: the kernel re-checks the action key ON THE JOB (``job_permissions``), so a
panel-only user can never pass even when a view forgets ``get_job_for``."""

import pytest

from apps.jobs.factories import JobPostFactory
from apps.jobs.kernel import transition_job
from apps.jobs.models import JobPost
from apps.masters.models import Department
from apps.requisitions.factories import member
from core.errors import Forbidden
from core.tenancy import build_context, system_context

pytestmark = pytest.mark.django_db


def test_a_panel_only_hiring_manager_is_refused_by_the_kernel(company, department):
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = member(company, ["hiring_manager"], departments=[other])
    job = JobPostFactory(
        company=company,
        requisition__department=department,
        panel=[hm, member(company, ["panel_member"])],
    )
    ctx = build_context(hm, company)
    assert ctx.has("jobs.submit_review")  # the company-wide key the old check trusted
    with pytest.raises(Forbidden):
        transition_job(job_id=job.pk, to_state="in_review", ctx=ctx)
    job.refresh_from_db()
    assert job.state == "draft"


def test_a_user_with_the_key_in_scope_still_passes(company, department):
    hm = member(company, ["hiring_manager"], departments=[department])
    job = JobPostFactory(company=company, requisition__department=department)
    done = transition_job(job_id=job.pk, to_state="in_review", ctx=build_context(hm, company))
    assert done.state == "in_review"


def test_the_system_context_may_close_posts(company):
    job = JobPostFactory(company=company, state="published")
    done = transition_job(job_id=job.pk, to_state="closed", ctx=system_context(company))
    assert done.state == "closed" and JobPost.objects.get(pk=job.pk).state == "closed"
