"""Job scoping (CONTRACTS 5.3, E05-E08)."""

import uuid

import pytest

from apps.jobs.factories import JobPostFactory, build_scoping_world
from apps.jobs.scoping import (
    PANEL_BASE_KEYS,
    get_job_for,
    job_permissions,
    job_permissions_for,
    panel_job_keys,
    visible_jobs,
)
from apps.requisitions.factories import add_member, member
from core.errors import Forbidden, NotFound
from core.permissions import registry
from core.tenancy import build_context, system_context

pytestmark = pytest.mark.django_db


@pytest.fixture
def w(company):
    return build_scoping_world(company)


def ids(qs):
    return {job.pk for job in qs}


def test_technical_admin_hr_admin_and_recruiter_see_every_company_job(w, tech_admin):
    expected = {j.pk for j in w.all_jobs}
    for user in (w.hr, w.rec, tech_admin):
        assert ids(visible_jobs(build_context(user, w.company))) == expected
    assert ids(visible_jobs(system_context(w.company))) == expected


def test_hiring_manager_sees_own_departments_and_named_jobs_only(w):
    ctx = build_context(w.hm, w.company)
    assert ids(visible_jobs(ctx)) == {w.j1.pk, w.jn.pk}  # dept 1 + named on a dept 2 job
    assert w.j2.pk not in ids(visible_jobs(ctx)) and w.jp.pk not in ids(visible_jobs(ctx))


def test_hiring_manager_without_departments_sees_only_named_jobs(w, company):
    lone = member(company, ["hiring_manager"])
    assert ids(visible_jobs(build_context(lone, company))) == set()
    w.j1.hiring_manager = lone
    w.j1.save()
    assert ids(visible_jobs(build_context(lone, company))) == {w.j1.pk}


def test_panel_user_sees_only_the_jobs_they_sit_on(w):
    assert ids(visible_jobs(build_context(w.panel_user, w.company))) == {w.jp.pk}
    assert ids(visible_jobs(build_context(w.other_panelist, w.company))) == {w.jp.pk}


def test_member_without_roles_and_off_panel_sees_nothing(w):
    assert ids(visible_jobs(build_context(w.nobody, w.company))) == set()


def test_user_with_two_roles_sees_the_union_e07(w, company):
    both = member(company, ["hiring_manager", "panel_member"], departments=[w.d1])
    w.jp.panel.add(both)
    assert ids(visible_jobs(build_context(both, company))) == {w.j1.pk, w.jp.pk}


def test_hr_admin_who_is_also_on_a_panel_still_sees_everything(w):
    w.jp.panel.add(w.hr)
    assert ids(visible_jobs(build_context(w.hr, w.company))) == {j.pk for j in w.all_jobs}


def test_other_company_jobs_are_never_visible(w, other_company, make_user, tech_admin):
    foreign = JobPostFactory(company=other_company, state="published")
    outsider = make_user(company=other_company, roles=["hr_admin"])
    assert ids(visible_jobs(build_context(outsider, other_company))) == {foreign.pk}
    for user in (w.hr, w.rec, w.hm, w.panel_user, tech_admin):
        assert foreign.pk not in ids(visible_jobs(build_context(user, w.company)))
    # a user of both companies sees each company's jobs only in that company's session
    both = make_user(company=w.company, roles=["recruiter"])
    add_member(both, other_company, ["recruiter"])
    assert foreign.pk not in ids(visible_jobs(build_context(both, w.company)))
    assert foreign.pk in ids(visible_jobs(build_context(both, other_company)))
    assert w.j1.pk not in ids(visible_jobs(build_context(both, other_company)))


def test_no_duplicates_when_several_rules_match(w):
    w.jn.panel.add(w.hm)  # HM by department, named, and on the panel of the same job
    qs = visible_jobs(build_context(w.hm, w.company))
    assert qs.count() == len(list(qs)) == len(ids(qs))


# --- job_permissions ---


def test_panel_keys_are_the_matrix_p_keys_and_the_registry_is_the_single_source():
    assert registry.PANEL_KEYS == {
        "applications.read_panel",
        "applications.notes",
        "applications.print",
        "assessments.view",
        "documents.view",
        "interviews.decide",
        "interviews.packet.view",
        "salary.forward",
    }
    assert registry.PANEL_ALSO_KEYS == {
        "applications.notes",
        "applications.print",
        "assessments.view",
        "documents.view",
        "interviews.packet.view",
    }
    assert PANEL_BASE_KEYS == {"interviews.view", "masters.view"}
    assert panel_job_keys() == registry.PANEL_KEYS | PANEL_BASE_KEYS
    panel_only = registry.PANEL_KEYS - registry.PANEL_ALSO_KEYS
    assert panel_only == {"applications.read_panel", "interviews.decide", "salary.forward"}


def test_job_permissions_add_panel_keys_only_on_the_jobs_panel(w):
    ctx = build_context(w.panel_user, w.company)
    on = job_permissions(ctx, w.jp)
    assert {"interviews.decide", "salary.forward", "applications.read_panel"} <= on
    assert registry.PANEL_KEYS <= on
    assert on == panel_job_keys()  # panel keys + interviews.view / masters.view, nothing else
    assert job_permissions(ctx, w.j2) == frozenset()  # not their job: nothing
    assert "jobs.approve" not in on and "jobs.view" not in on


def test_other_people_on_a_job_get_no_panel_only_keys(w):
    panel_only = registry.PANEL_KEYS - registry.PANEL_ALSO_KEYS
    for user in (w.hr, w.rec, w.hm):
        ctx = build_context(user, w.company)
        assert not job_permissions(ctx, w.jp) & panel_only


def test_hr_admin_never_holds_decide_or_forward_even_on_a_panel_they_are_not_on(w):
    ctx = build_context(w.hr, w.company)
    assert "interviews.decide" not in job_permissions(ctx, w.jp)
    w.jp.panel.add(w.hr)
    on = job_permissions(ctx, w.jp)
    assert "interviews.decide" in on and ctx.perms <= on  # staff scope + panel = union


def test_role_keys_do_not_leak_onto_a_job_seen_only_through_the_panel(w, company):
    """HM of dept 1 on the panel of a dept 2 job (not the named HM): panel keys there only."""
    w.jp.panel.add(w.hm)
    ctx = build_context(w.hm, company)
    on = job_permissions(ctx, w.jp)
    assert on == panel_job_keys()
    for key in (
        "applications.read",
        "jobs.create",
        "jobs.view",
        "offers.release",
        "documents.request",
        "applications.move",
        "offers.view",
    ):
        assert key not in on, key
    for key in (
        "interviews.decide",
        "salary.forward",
        "applications.read_panel",
        "documents.view",
        "interviews.packet.view",
        "applications.notes",
    ):
        assert key in on, key
    own = job_permissions(ctx, w.j1)  # their own department keeps the role keys, no panel keys
    assert own == ctx.perms and "interviews.decide" not in own


@pytest.mark.parametrize(
    "need",
    ["applications.read", "jobs.create", "offers.release", "documents.request", "jobs.view"],
)
def test_hiring_manager_on_a_foreign_panel_is_forbidden_role_actions(w, company, need):
    w.jp.panel.add(w.hm)
    ctx = build_context(w.hm, company)
    assert w.jp.pk in ids(visible_jobs(ctx))
    with pytest.raises(Forbidden):
        get_job_for(ctx, w.jp.pk, need=need)


def test_hiring_manager_on_a_foreign_panel_may_do_the_panel_actions(w, company):
    w.jp.panel.add(w.hm)
    ctx = build_context(w.hm, company)
    for key in (
        "interviews.decide",
        "salary.forward",
        "assessments.view",
        "documents.view",
        "interviews.packet.view",
        "applications.read_panel",
        "interviews.view",
    ):
        assert get_job_for(ctx, w.jp.pk, need=key) == w.jp


def test_technical_admin_holds_everything(w, tech_admin):
    ctx = build_context(tech_admin, w.company)
    assert job_permissions(ctx, w.jp) == registry.PERMISSION_KEYS


# --- get_job_for ---


def test_get_job_for_returns_visible_jobs_with_the_key(w):
    assert get_job_for(build_context(w.rec, w.company), w.j2.pk, need="jobs.view") == w.j2
    assert get_job_for(build_context(w.hm, w.company), w.jn.pk, need="jobs.create") == w.jn
    assert (
        get_job_for(build_context(w.panel_user, w.company), w.jp.pk, need="assessments.view")
        == w.jp
    )


def test_get_job_for_is_404_when_not_visible(w):
    with pytest.raises(NotFound):
        get_job_for(build_context(w.hm, w.company), w.j2.pk, need="jobs.view")
    with pytest.raises(NotFound):
        get_job_for(build_context(w.panel_user, w.company), w.j1.pk, need="assessments.view")
    with pytest.raises(NotFound):
        get_job_for(build_context(w.nobody, w.company), w.j1.pk, need="jobs.view")
    with pytest.raises(NotFound):
        get_job_for(build_context(w.hr, w.company), uuid.uuid4(), need="jobs.view")
    with pytest.raises(NotFound):
        get_job_for(build_context(w.hr, w.company), "not-a-uuid", need="jobs.view")


def test_get_job_for_is_403_when_visible_but_the_key_is_missing(w):
    with pytest.raises(Forbidden) as caught:
        get_job_for(build_context(w.rec, w.company), w.j1.pk, need="jobs.approve")
    assert caught.value.code == "FORBIDDEN"
    with pytest.raises(Forbidden):  # the panel member sees the job but holds no jobs.view
        get_job_for(build_context(w.panel_user, w.company), w.jp.pk, need="jobs.view")
    with pytest.raises(Forbidden):  # panel keys only on the panel's own job
        get_job_for(build_context(w.hm, w.company), w.jn.pk, need="interviews.decide")


def test_get_job_for_other_company_is_404_even_for_technical_admin(w, other_company, tech_admin):
    foreign = JobPostFactory(company=other_company, state="published")
    for user in (w.hr, tech_admin):
        with pytest.raises(NotFound):
            get_job_for(build_context(user, w.company), foreign.pk, need="jobs.view")
    with pytest.raises(NotFound):
        get_job_for(system_context(w.company), foreign.pk, need="jobs.view")


def test_job_permissions_for_agrees_with_job_permissions_for_every_user_and_job(
    w, django_assert_num_queries
):
    """The one-query version used by list pages must give exactly the per-job answer (U64)."""
    w.jp.panel.add(w.hm)  # a hiring manager with a seat outside their department
    jobs = list(visible_jobs(system_context(w.company)))
    for user in (w.hr, w.rec, w.hm, w.panel_user, w.nobody):
        ctx = build_context(user, w.company)
        bulk = job_permissions_for(ctx, jobs)
        assert bulk == {job.pk: job_permissions(ctx, job) for job in jobs}
    ctx = build_context(w.hm, w.company)
    with django_assert_num_queries(1):
        job_permissions_for(ctx, jobs)


def test_job_permissions_for_gives_nothing_on_another_companys_job(w, other_company):
    foreign = JobPostFactory(company=other_company, state="published")
    foreign.panel.add(w.panel_user)
    ctx = build_context(w.panel_user, w.company)
    assert job_permissions_for(ctx, [foreign]) == {foreign.pk: frozenset()}
