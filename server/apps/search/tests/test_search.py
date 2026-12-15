"""Global search: scope, masking, limits, validation, rate limit, no search text recorded (U23 C2)."""

import datetime as dt

import pytest
import time_machine

from apps.applications.factories import ApplicationFactory
from apps.candidates.factories import CandidateFactory
from apps.jobs.factories import JobPostFactory, build_scoping_world
from core.models import Event
from core.testing.asserts import assert_other_company_denied, assert_problem

pytestmark = pytest.mark.django_db
URL = "/api/v1/c/vdtc/search"
TOKEN = "Zorbax"


def find(client, text):
    resp = client.get(URL, {"search": text})
    assert resp.status_code == 200, resp.content
    return resp.json()["results"]


def ids(rows, kind):
    return {r["id"] for r in rows if r["kind"] == kind}


@pytest.fixture
def w(company):
    world = build_scoping_world(company)
    for i, a in enumerate(world.all_apps):
        a.candidate.full_name = f"{TOKEN} Person {i}"
        a.candidate.save()
    for job in world.all_jobs:
        job.title = f"{TOKEN} role {job.title}"
        job.save()
    return world


def test_hr_admin_finds_every_application_and_job_of_the_company(api, w):
    rows = find(api(w.hr), TOKEN.lower())
    assert ids(rows, "application") == {str(a.pk) for a in w.all_apps}
    assert ids(rows, "job") == {str(j.pk) for j in w.all_jobs}


def test_result_shape_and_routes(api, w, company):
    rows = find(api(w.hr), TOKEN)
    for row in rows:
        assert set(row) == {"kind", "id", "title", "subtitle", "to"}
    app_row = next(r for r in rows if r["id"] == str(w.a1.pk))
    assert app_row["to"] == f"/c/vdtc/applicants/{w.a1.pk}"
    assert app_row["title"] == w.a1.candidate.full_name
    assert w.a1.number in app_row["subtitle"]
    job_row = next(r for r in rows if r["id"] == str(w.j1.pk))
    assert job_row["to"] == f"/c/vdtc/jobs/{w.j1.pk}"  # published: the job page (U51)


def test_hiring_manager_sees_only_their_departments_and_named_jobs(api, w):
    rows = find(api(w.hm), TOKEN)
    assert ids(rows, "job") == {str(w.j1.pk), str(w.jn.pk)}  # dept 1 and the job they manage
    assert ids(rows, "application") == {str(w.a1.pk), str(w.an.pk)}
    assert str(w.a2.pk) not in ids(rows, "application")


def test_recruiter_sees_everything_like_the_lists(api, w):
    rows = find(api(w.rec), TOKEN)
    assert ids(rows, "application") == {str(a.pk) for a in w.all_apps}


def test_panel_member_sees_only_panel_jobs_and_applications_with_a_live_interview(api, w):
    rows = find(api(w.panel_user), TOKEN)
    assert ids(rows, "application") == {str(w.ap_live.pk)}  # not cancelled-only, not none
    assert ids(rows, "job") == {str(w.jp.pk)}
    job_row = next(r for r in rows if r["kind"] == "job")
    # a panel seat on a live job opens the limited job page, never the builder
    assert job_row["to"] == f"/c/vdtc/jobs/{w.jp.pk}"


def test_a_member_without_roles_or_panel_finds_nothing(api, w):
    assert find(api(w.nobody), TOKEN) == []


def test_another_companys_rows_never_appear(api, w, other_company):
    job = JobPostFactory(company=other_company, state="published", title=f"{TOKEN} elsewhere")
    foreign = ApplicationFactory(job_post=job)
    foreign.candidate.full_name = f"{TOKEN} Foreign"
    foreign.candidate.save()
    for user in (w.hr, w.rec):
        rows = find(api(user), TOKEN)
        assert str(foreign.pk) not in ids(rows, "application")
        assert str(job.pk) not in ids(rows, "job")


def test_other_company_user_is_refused(api, outsider):
    assert_other_company_denied(api(outsider), "get", f"{URL}?search=ab")


def test_search_by_application_number_prefix(api, w):
    prefix = w.a1.number[:-2]
    rows = find(api(w.hr), prefix)
    assert str(w.a1.pk) in ids(rows, "application")
    middle = find(api(w.hr), w.a1.number[5:])  # not a prefix: a number match is by prefix only
    assert str(w.a1.pk) not in ids(middle, "application")


def test_email_and_phone_are_never_searched(api, w):
    candidate = CandidateFactory(email="rare.mailbox@example.com", phone="+919812345678")
    ApplicationFactory(job_post=w.j1, candidate=candidate)
    assert find(api(w.hr), "rare.mailbox") == []
    assert find(api(w.hr), "9812345678") == []
    assert find(api(w.hr), "example.com") == []


def test_results_are_capped_at_ten_per_kind(api, w, company):
    for i in range(12):
        job = JobPostFactory(company=company, state="published", title=f"Capcheck {i}")
        ApplicationFactory(job_post=job)
    for a in ApplicationFactory.create_batch(12, job_post=w.j1):
        a.candidate.full_name = f"Capcheck {a.pk}"
        a.candidate.save()
    rows = find(api(w.hr), "Capcheck")
    assert len([r for r in rows if r["kind"] == "application"]) == 10
    assert len([r for r in rows if r["kind"] == "job"]) == 10


@pytest.mark.parametrize("text", ["", "a", " a ", "   "])
def test_short_text_is_a_validation_error(api, w, text):
    body = assert_problem(api(w.hr).get(URL, {"search": text}), 400, "VALIDATION_ERROR")
    assert body["fieldErrors"]["search"]


def test_overlong_text_is_a_validation_error_and_no_parameter_finds_nothing(api, w):
    assert api(w.hr).get(URL).json() == {"results": []}
    assert_problem(api(w.hr).get(URL, {"search": "x" * 101}), 400, "VALIDATION_ERROR")


def test_wildcards_are_treated_as_text(api, w):
    assert find(api(w.hr), "%%") == []
    assert find(api(w.hr), "__") == []


def test_rate_limit_is_60_a_minute_per_user(api, w):
    # fixed one-minute windows: keep every call inside one window (a past moment), and sign in
    # inside the frozen clock so the tokens are valid at that moment
    with time_machine.travel(dt.datetime(2026, 12, 1, 10, 0, 5, tzinfo=dt.UTC), tick=False):
        client = api(w.hr)
        for _ in range(60):
            assert client.get(URL, {"search": "ab"}).status_code == 200
        assert_problem(client.get(URL, {"search": "ab"}), 429, "RATE_LIMITED")
        other = api(w.rec).get(URL, {"search": "ab"})
        assert other.status_code == 200  # another user is unaffected


def test_the_search_text_is_not_recorded_in_events_or_logs(api, w, capsys):
    secret = "Qwertyuiop-Marker"
    before = Event.objects.count()
    assert find(api(w.hr), secret) == []
    out = capsys.readouterr()
    assert secret not in out.out and secret not in out.err
    assert Event.objects.count() == before
    assert not Event.objects.filter(payload__icontains=secret).exists()


def test_technical_admin_without_membership_can_search(api, tech_admin, w):
    assert ids(find(api(tech_admin), TOKEN), "job") == {str(j.pk) for j in w.all_jobs}


@pytest.mark.parametrize("state", ["published", "paused", "closed", "archived"])
def test_live_jobs_lead_to_the_job_page(api, w, state):
    w.j1.state = state
    w.j1.save()
    for user in (w.hr, w.rec, w.hm):
        row = next(r for r in find(api(user), TOKEN) if r["id"] == str(w.j1.pk))
        assert row["to"] == f"/c/vdtc/jobs/{w.j1.pk}", (state, user.email)


@pytest.mark.parametrize("state", ["draft", "in_review", "approved"])
def test_jobs_before_publishing_lead_to_the_builder(api, w, state):
    w.j1.state = state
    w.j1.save()
    for user in (w.hr, w.rec, w.hm):
        row = next(r for r in find(api(user), TOKEN) if r["id"] == str(w.j1.pk))
        assert row["to"] == f"/c/vdtc/jobs/{w.j1.pk}/build", (state, user.email)


def test_a_panel_member_never_gets_the_builder_for_a_job_before_publishing(api, w):
    w.jp.state = "approved"
    w.jp.save()
    row = next(r for r in find(api(w.panel_user), TOKEN) if r["id"] == str(w.jp.pk))
    assert row["to"] == "/c/vdtc/applicants"


def test_interviews_view_alone_is_not_a_panel_seat(api, w, monkeypatch):
    """A role key ``interviews.view`` without ``jobs.view`` and without a real seat on the panel
    must not produce a /jobs/<id> link that the job page would refuse."""
    monkeypatch.setattr(
        "apps.search.selectors.job_permissions", lambda ctx, job: frozenset({"interviews.view"})
    )
    rows = find(api(w.hr), TOKEN)
    for row in (r for r in rows if r["kind"] == "job" and r["id"] != str(w.jp.pk)):
        assert row["to"] == "/c/vdtc/applicants", row
    # w.hr is not on the panel of jp, so even there no job page link
    jp_row = next(r for r in rows if r["id"] == str(w.jp.pk))
    assert jp_row["to"] == "/c/vdtc/applicants"


def test_a_real_panel_seat_opens_the_job_page_for_a_staff_user_without_jobs_view(
    api, w, monkeypatch
):
    w.jp.panel.add(w.hr)
    monkeypatch.setattr(
        "apps.search.selectors.job_permissions", lambda ctx, job: frozenset({"interviews.view"})
    )
    rows = find(api(w.hr), TOKEN)
    jp_row = next(r for r in rows if r["id"] == str(w.jp.pk))
    assert jp_row["to"] == f"/c/vdtc/jobs/{w.jp.pk}"
    j1_row = next(r for r in rows if r["id"] == str(w.j1.pk))
    assert j1_row["to"] == "/c/vdtc/applicants"
