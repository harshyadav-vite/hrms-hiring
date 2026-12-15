"""``GET applications/stage-counts?job=`` (U51): the numbers behind the job page's tabs.

API1 BOLA: every call is job-scoped on the server and counted through ``readable_applications``,
so a job of another company or outside the caller's scope is 404, and a panel member's counts never
go beyond the applications with a live interview.
"""

from __future__ import annotations

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.selectors import Viewer, board_payload, readable_applications
from apps.applications.tests.conftest import BASE
from apps.jobs.factories import JobPostFactory
from apps.stages.factories import PipelineStageFactory, make_template
from apps.stages.models import StageTemplate, StageTemplateItem
from core.tenancy import build_context
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def counts(client, job_id, **extra):
    resp = client.get(f"{BASE}/applications/stage-counts", {"job": str(job_id), **extra})
    assert resp.status_code == 200, resp.content[:300]
    return resp.json()


def by_key(rows):
    return {row["key"]: row["count"] for row in rows}


def fill(job):
    """Open ones in applied (x2), screening, shortlisted, interview, documents, offer; hired; and
    one of each closed stage."""
    for stage in (
        "applied",
        "applied",
        "screening",
        "shortlisted",
        "interview",
        "documents",
        "offer",
        "hired",
        "rejected",
        "withdrawn",
        "offer_declined",
    ):
        ApplicationFactory(job_post=job, stage=stage)


# --- the payload -------------------------------------------------------------------------------


def test_counts_in_pipeline_order_with_closed_and_totals(w, api):
    fill(w.j1)  # w.a1 is a second "applied" on j1
    body = counts(api(w.hr), w.j1.pk)
    assert body["jobId"] == str(w.j1.pk)
    assert [r["key"] for r in body["stages"]] == [
        "applied",
        "screening",
        "shortlisted",
        "interview",
        "documents",
        "offer",
        "hired",
    ]
    assert [r["label"] for r in body["stages"]][:3] == ["Applied", "Screening", "Shortlisted"]
    assert by_key(body["stages"]) == {
        "applied": 3,
        "screening": 1,
        "shortlisted": 1,
        "interview": 1,
        "documents": 1,
        "offer": 1,
        "hired": 1,
    }
    assert [r["key"] for r in body["closed"]] == ["rejected", "withdrawn", "offer_declined"]
    assert [r["label"] for r in body["closed"]] == ["Rejected", "Withdrawn", "Offer declined"]
    assert by_key(body["closed"]) == {"rejected": 1, "withdrawn": 1, "offer_declined": 1}
    # open = what ``?open=true`` lists: everything except hired and the closed stages
    assert body["open"] == 8
    assert body["total"] == 12


def test_a_job_without_applications_returns_zeros(w, api, company):
    job = JobPostFactory(company=company, state="published")
    body = counts(api(w.hr), job.pk)
    assert body["open"] == 0 and body["total"] == 0
    assert all(r["count"] == 0 for r in body["stages"] + body["closed"])


def test_counts_only_the_asked_job(w, api):
    fill(w.j2)
    body = counts(api(w.hr), w.j1.pk)
    assert body["total"] == 1  # only a1


def test_custom_stages_follow_the_template_order(w, api):
    s1, s2 = PipelineStageFactory(company=w.company), PipelineStageFactory(company=w.company)
    template = StageTemplate.objects.create(company=w.company, name="T", is_default=True)
    StageTemplateItem.objects.create(template=template, stage=s1, position=1)
    StageTemplateItem.objects.create(template=template, stage=s2, position=3)
    ApplicationFactory(job_post=w.j1, stage=f"custom:{s2.pk}")
    ApplicationFactory(job_post=w.j1, stage=f"custom:{s2.pk}")
    ApplicationFactory(job_post=w.j1, stage="screening")
    body = counts(api(w.rec), w.j1.pk)
    assert [r["key"] for r in body["stages"]] == [
        "applied",
        f"custom:{s1.pk}",
        "screening",
        f"custom:{s2.pk}",
        "shortlisted",
        "interview",
        "documents",
        "offer",
        "hired",
    ]
    assert by_key(body["stages"])[f"custom:{s2.pk}"] == 2
    assert by_key(body["stages"])[f"custom:{s1.pk}"] == 0
    assert [r["label"] for r in body["stages"]][1] == s1.name


def test_a_job_uses_its_own_template_not_the_default(w, api):
    own = PipelineStageFactory(company=w.company)
    other = PipelineStageFactory(company=w.company)
    make_template(w.company, other)  # company default
    w.j1.stage_template = make_template(w.company, own, default=False)
    w.j1.save()
    keys = [r["key"] for r in counts(api(w.hr), w.j1.pk)["stages"]]
    assert f"custom:{own.pk}" in keys and f"custom:{other.pk}" not in keys


def test_a_stage_left_out_of_the_template_that_still_holds_applications_is_listed(w, api):
    stray = PipelineStageFactory(company=w.company)
    ApplicationFactory(job_post=w.j1, stage=f"custom:{stray.pk}")
    body = counts(api(w.hr), w.j1.pk)
    assert by_key(body["stages"])[f"custom:{stray.pk}"] == 1
    assert body["open"] == 2  # a1 + the stray one


def test_the_payload_has_numbers_and_labels_only(w, api):
    fill(w.j1)
    body = counts(api(w.hr), w.j1.pk)
    assert set(body) == {"jobId", "stages", "closed", "open", "total"}
    for row in body["stages"] + body["closed"]:
        assert set(row) == {"key", "label", "count"}
        assert isinstance(row["count"], int)
    text = str(body)
    assert w.a1.candidate.email not in text and w.a1.number not in text


def test_counts_equal_the_board_and_the_grid(w, api):
    fill(w.j1)
    client = api(w.hr)
    body = counts(client, w.j1.pk)
    ctx = build_context(w.hr, w.company)
    board = board_payload(ctx, w.j1, Viewer(ctx))
    assert {c["stage"]: c["count"] for c in board["columns"]} == by_key(body["stages"])
    assert {c["stage"]: c["count"] for c in board["closed"]} == by_key(body["closed"])
    for key, n in {**by_key(body["stages"]), **by_key(body["closed"])}.items():
        grid = client.get(f"{BASE}/applications", {"job": str(w.j1.pk), "stage": key}).json()
        assert len(grid["results"]) == n, key


def test_counting_is_one_grouped_query(w, api, django_assert_max_num_queries):
    fill(w.j1)
    client = api(w.hr)
    counts(client, w.j1.pk)  # warm caches (session, permissions)
    with django_assert_max_num_queries(14):
        counts(client, w.j1.pk)


# --- who may ask (allowed / denied / other company) -------------------------------------------


@pytest.mark.parametrize("who", ["hr", "rec"])
def test_company_wide_staff_may_count_any_job(w, api, who):
    for job in (w.j1, w.j2, w.jn, w.jp):
        assert counts(api(getattr(w, who)), job.pk)["total"] >= 1


def test_hiring_manager_counts_own_department_and_named_jobs_only(w, api):
    client = api(w.hm)
    assert counts(client, w.j1.pk)["total"] == 1  # department 1
    assert counts(client, w.jn.pk)["total"] == 1  # named hiring manager
    assert_problem(
        client.get(f"{BASE}/applications/stage-counts", {"job": str(w.j2.pk)}), 404, "NOT_FOUND"
    )


def test_panel_only_member_counts_only_applications_with_a_live_interview(w, api):
    body = counts(api(w.panel_user), w.jp.pk)
    assert body["total"] == 1 and body["open"] == 1
    assert by_key(body["stages"])["interview"] == 1
    # ap_cancelled (shortlisted, only a cancelled interview) and ap_none (applied) stay out
    assert by_key(body["stages"])["shortlisted"] == 0 and by_key(body["stages"])["applied"] == 0
    ctx = build_context(w.panel_user, w.company)
    assert (
        readable_applications(ctx).filter(job_post=w.jp).count() == body["total"]
    )  # same scope as the grid


def test_panel_only_member_gets_nothing_for_a_job_without_a_seat(w, api):
    client = api(w.panel_user)
    for job in (w.j1, w.j2, w.jn):
        assert_problem(
            client.get(f"{BASE}/applications/stage-counts", {"job": str(job.pk)}), 404, "NOT_FOUND"
        )


def test_cancelling_the_only_interview_removes_it_from_a_panel_members_counts(w, api):
    w.ap_live.interviews.update(state="cancelled")
    assert counts(api(w.panel_user), w.jp.pk)["total"] == 0


def test_role_keys_do_not_leak_onto_a_panel_job_of_a_hiring_manager(w, api):
    w.jp.panel.add(w.hm)  # HM of dept 1 sits on the panel of dept 2's job
    body = counts(api(w.hm), w.jp.pk)
    assert body["total"] == 1  # only the live interview, not all three applications


def test_hr_admin_on_a_panel_still_counts_every_application(w, api):
    w.jp.panel.add(w.hr)
    assert counts(api(w.hr), w.jp.pk)["total"] == 3


def test_a_user_with_no_key_and_no_seat_is_refused(w, api):
    resp = api(w.nobody).get(f"{BASE}/applications/stage-counts", {"job": str(w.j1.pk)})
    assert_problem(resp, 403, "FORBIDDEN")


def test_another_companys_job_is_404_and_leaks_nothing(w, api, foreign):
    client = api(w.hr)
    resp = client.get(f"{BASE}/applications/stage-counts", {"job": str(foreign.job_post_id)})
    assert_problem(resp, 404, "NOT_FOUND")
    assert foreign.job_post.title not in resp.content.decode()


def test_a_user_of_another_company_is_refused(w, api, outsider):
    assert_other_company_denied(
        api(outsider), "get", f"{BASE}/applications/stage-counts?job={w.j1.pk}"
    )


def test_permission_matrix(w, api, outsider):
    assert_permission_matrix(
        f"{BASE}/applications/stage-counts?job={w.j1.pk}",
        "get",
        allowed=[w.hr, w.rec, w.hm, w.panel_user],
        denied=[w.nobody, outsider],
    )


@pytest.mark.parametrize("value", ["", "not-a-uuid", "1", "' OR 1=1 --"])
def test_a_missing_or_malformed_job_is_400(w, api, value):
    resp = api(w.hr).get(f"{BASE}/applications/stage-counts", {"job": value})
    assert resp.status_code == 400
    assert resp.json()["fieldErrors"]["job"]


def test_job_param_is_required(w, api):
    assert api(w.hr).get(f"{BASE}/applications/stage-counts").status_code == 400


def test_post_is_not_allowed(w, api):
    resp = api(w.hr).post(f"{BASE}/applications/stage-counts", {}, format="json")
    assert resp.status_code == 405


def test_anonymous_is_401(anon_api, w):
    assert anon_api.get(f"{BASE}/applications/stage-counts?job={w.j1.pk}").status_code == 401
