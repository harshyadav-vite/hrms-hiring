"""Application scoping (CONTRACTS 5.3, plan "The panel")."""

import uuid

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.scoping import get_application_for, visible_applications
from apps.interviews.factories import InterviewFactory
from apps.jobs.factories import JobPostFactory, build_scoping_world
from apps.requisitions.factories import member
from core.errors import Forbidden, NotFound
from core.tenancy import build_context, system_context

pytestmark = pytest.mark.django_db


@pytest.fixture
def w(company):
    return build_scoping_world(company)


def ids(qs):
    return {a.pk for a in qs}


def pks(*apps):
    return {a.pk for a in apps}


def test_recruiter_hr_admin_and_technical_admin_see_all_applications(w, tech_admin):
    expected = {a.pk for a in w.all_apps}
    for user in (w.rec, w.hr, tech_admin):
        assert ids(visible_applications(build_context(user, w.company))) == expected
    assert ids(visible_applications(system_context(w.company))) == expected


def test_hiring_manager_sees_applications_of_own_and_named_jobs_only(w):
    ctx = build_context(w.hm, w.company)
    assert ids(visible_applications(ctx)) == pks(w.a1, w.an)


def test_panel_user_sees_only_applications_with_a_live_interview(w):
    ctx = build_context(w.panel_user, w.company)
    assert ids(visible_applications(ctx, need="applications.read_panel")) == pks(w.ap_live)
    # a panel seat does not grant the staff read key
    assert ids(visible_applications(ctx, need="applications.read")) == set()
    # the other panelist sees the same candidates: no one-to-one assignment
    other = build_context(w.other_panelist, w.company)
    assert ids(visible_applications(other, need="applications.read_panel")) == pks(w.ap_live)


@pytest.mark.parametrize("state", ["scheduled", "postponed", "completed"])
def test_any_non_cancelled_interview_makes_the_application_visible_to_the_panel(w, state):
    InterviewFactory(application=w.ap_none, state=state)
    ctx = build_context(w.panel_user, w.company)
    assert w.ap_none.pk in ids(visible_applications(ctx, need="applications.read_panel"))


def test_cancelling_the_only_interview_hides_the_application_from_the_panel(w):
    interview = w.ap_live.interviews.get()
    interview.state = "cancelled"
    interview.save()
    ctx = build_context(w.panel_user, w.company)
    assert ids(visible_applications(ctx, need="applications.read_panel")) == set()


def test_panel_also_keys_work_on_the_panel_jobs_applications(w):
    ctx = build_context(w.panel_user, w.company)
    for key in (
        "applications.notes",
        "applications.print",
        "interviews.packet.view",
        "assessments.view",
        "documents.view",
        "interviews.decide",
        "interviews.view",
    ):
        assert ids(visible_applications(ctx, need=key)) == pks(w.ap_live), key
    assert ids(visible_applications(ctx, need="applications.move")) == set()  # not a panel key


def test_panel_user_does_not_see_other_jobs_applications(w):
    ctx = build_context(w.panel_user, w.company)
    seen = ids(visible_applications(ctx, need="applications.read_panel"))
    assert not seen & pks(w.a1, w.a2, w.an)


def test_user_with_two_roles_sees_the_union(w, company):
    both = member(company, ["hiring_manager", "panel_member"], departments=[w.d1])
    w.jp.panel.add(both)
    ctx = build_context(both, company)
    # applications.read is a role key: only on the HM's staff-scope job. The panel job adds only
    # panel keys, so read_panel is how the same person sees its live interviews.
    assert ids(visible_applications(ctx)) == pks(w.a1)
    assert ids(visible_applications(ctx, need="applications.read_panel")) == pks(w.ap_live)


def test_role_keys_do_not_leak_onto_applications_of_a_panel_only_job(w, company):
    w.jp.panel.add(w.hm)  # HM of dept 1, panel member of the dept 2 job jp
    ctx = build_context(w.hm, company)
    jp_apps = pks(w.ap_live, w.ap_cancelled, w.ap_none)
    assert jp_apps & ids(visible_applications(ctx)) == set()
    assert ids(visible_applications(ctx, need="applications.read_panel")) == pks(w.ap_live)
    for key in ("applications.read", "applications.move", "applications.export"):
        with pytest.raises(Forbidden):  # visible through the panel, but not with a role key
            get_application_for(ctx, w.ap_live.pk, need=key)
        with pytest.raises(NotFound):  # no live interview: not theirs at all
            get_application_for(ctx, w.ap_none.pk, need=key)
    assert get_application_for(ctx, w.ap_live.pk, need="interviews.decide") == w.ap_live
    with pytest.raises(NotFound):
        get_application_for(ctx, w.ap_none.pk, need="interviews.decide")


def test_hr_admin_on_a_panel_still_sees_all_applications_of_that_job(w):
    w.jp.panel.add(w.hr)
    ctx = build_context(w.hr, w.company)
    assert pks(w.ap_live, w.ap_cancelled, w.ap_none) <= ids(visible_applications(ctx))


def test_key_the_user_lacks_gives_nothing(w):
    assert (
        ids(visible_applications(build_context(w.rec, w.company), need="applications.restore"))
        == set()
    )
    assert ids(visible_applications(build_context(w.nobody, w.company))) == set()


def test_other_company_applications_are_never_visible(w, other_company, make_user, tech_admin):
    foreign = ApplicationFactory(job_post=JobPostFactory(company=other_company, state="published"))
    InterviewFactory(application=foreign)
    outsider = make_user(company=other_company, roles=["hr_admin"])
    assert ids(visible_applications(build_context(outsider, other_company))) == pks(foreign)
    for user in (w.hr, w.rec, w.hm, w.panel_user, tech_admin):
        ctx = build_context(user, w.company)
        for key in ("applications.read", "applications.read_panel"):
            assert foreign.pk not in ids(visible_applications(ctx, need=key))


def test_get_application_for_returns_visible_applications(w):
    got = get_application_for(build_context(w.rec, w.company), w.a2.pk, need="applications.read")
    assert got == w.a2
    got = get_application_for(
        build_context(w.panel_user, w.company), w.ap_live.pk, need="applications.read_panel"
    )
    assert got == w.ap_live
    got = get_application_for(build_context(w.hm, w.company), w.an.pk, need="applications.read")
    assert got == w.an


def test_get_application_for_is_404_when_outside_scope(w):
    with pytest.raises(NotFound):
        get_application_for(build_context(w.hm, w.company), w.a2.pk, need="applications.read")
    with pytest.raises(NotFound):  # panel user: no live interview
        get_application_for(
            build_context(w.panel_user, w.company), w.ap_none.pk, need="applications.read_panel"
        )
    with pytest.raises(NotFound):
        get_application_for(
            build_context(w.panel_user, w.company),
            w.ap_cancelled.pk,
            need="applications.read_panel",
        )
    with pytest.raises(NotFound):  # another job entirely
        get_application_for(
            build_context(w.panel_user, w.company), w.a1.pk, need="applications.read_panel"
        )
    with pytest.raises(NotFound):
        get_application_for(build_context(w.nobody, w.company), w.a1.pk, need="applications.read")
    with pytest.raises(NotFound):
        get_application_for(build_context(w.hr, w.company), uuid.uuid4(), need="applications.read")
    with pytest.raises(NotFound):
        get_application_for(build_context(w.hr, w.company), "junk", need="applications.read")


def test_get_application_for_is_403_when_visible_but_key_missing(w):
    with pytest.raises(Forbidden) as caught:
        get_application_for(build_context(w.rec, w.company), w.a1.pk, need="applications.restore")
    assert caught.value.code == "FORBIDDEN"
    with pytest.raises(Forbidden):  # HM may read but not move
        get_application_for(build_context(w.hm, w.company), w.a1.pk, need="applications.move")
    with pytest.raises(Forbidden):  # panel user sees the candidate but cannot move them
        get_application_for(
            build_context(w.panel_user, w.company), w.ap_live.pk, need="applications.move"
        )


def test_get_application_for_other_company_is_404_never_403(w, other_company, tech_admin):
    foreign = ApplicationFactory(job_post=JobPostFactory(company=other_company, state="published"))
    for user in (w.hr, w.rec, w.hm, w.panel_user, w.nobody, tech_admin):
        for key in ("applications.read", "applications.restore", "applications.read_panel"):
            with pytest.raises(NotFound):
                get_application_for(build_context(user, w.company), foreign.pk, need=key)
    with pytest.raises(NotFound):
        get_application_for(system_context(w.company), foreign.pk, need="applications.read")
