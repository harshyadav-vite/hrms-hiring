"""Panel-only users on panel-only jobs hold panel keys and nothing else (U06 fix, AS-08, CONTRACTS 4.6).

There are no job or application URLs on main yet (they arrive with later units), so this checks the
scoping layer those endpoints will call: ``job_permissions`` and ``get_job_for``, through a real
``CompanyContext`` built the way the API builds one.
"""

from __future__ import annotations

import pytest

from apps.jobs.factories import JobPostFactory
from apps.jobs.scoping import get_job_for, job_permissions, panel_job_keys
from core.errors import DomainError
from core.permissions import registry
from core.tenancy import build_context

# Keys a role holds on a job it is staff for. None of them may appear on a panel-only job.
ROLE_ONLY_ON_JOBS = {
    "jobs.view",
    "jobs.create",
    "jobs.publish",
    "jobs.approve",
    "applications.read",
    "applications.move",
    "applications.reject",
    "offers.view",
    "offers.release",
    "documents.request",
    "forms.edit",
    "masters.manage",
    "assessments.manage",
    "checklists.manage",
}


@pytest.fixture
def panel_job(co_a, panel_user, make_user):
    other = make_user(company=co_a, roles=["panel_member"])
    return JobPostFactory(company=co_a, state="published", panel=[panel_user, other])


@pytest.fixture
def other_job(co_a):
    """A published job whose panel does not include the panel user."""
    return JobPostFactory(company=co_a, state="published")


def test_a_panel_only_user_holds_exactly_the_panel_keys_on_their_job(panel_user, co_a, panel_job):
    ctx = build_context(panel_user, co_a)
    assert ctx.roles == {"panel_member"}
    held = job_permissions(ctx, panel_job)
    assert held == panel_job_keys()
    assert not (held & ROLE_ONLY_ON_JOBS), held & ROLE_ONLY_ON_JOBS


def test_the_panel_keys_are_the_registry_keys_plus_the_panel_base(panel_user, co_a, panel_job):
    held = job_permissions(build_context(panel_user, co_a), panel_job)
    assert registry.PANEL_KEYS <= held
    assert {"interviews.view", "masters.view"} <= held


def test_a_panel_user_sees_their_job_but_not_a_role_key_on_it(panel_user, co_a, panel_job):
    ctx = build_context(panel_user, co_a)
    with pytest.raises(DomainError) as refused:
        get_job_for(ctx, panel_job.pk, need="jobs.publish")
    assert refused.value.code == "FORBIDDEN"
    assert get_job_for(ctx, panel_job.pk, need="applications.read_panel").pk == panel_job.pk


def test_a_job_the_panel_user_does_not_sit_on_is_not_found(panel_user, co_a, other_job):
    ctx = build_context(panel_user, co_a)
    assert job_permissions(ctx, other_job) == frozenset()
    with pytest.raises(DomainError) as missing:
        get_job_for(ctx, other_job.pk, need="applications.read_panel")
    assert missing.value.code == "NOT_FOUND"


def test_a_hiring_manager_on_a_panel_of_another_department_gets_panel_keys_only(
    make_user, co_a, department, panel_job
):
    """A hiring manager of department 1 who sits on a department 2 panel: no role key there."""
    hm = make_user(company=co_a, roles=["hiring_manager"], departments=[department])
    panel_job.panel.add(hm)
    held = job_permissions(build_context(hm, co_a), panel_job)
    assert held == panel_job_keys()
    assert not (held & {"applications.read", "jobs.create", "offers.release", "documents.request"})
