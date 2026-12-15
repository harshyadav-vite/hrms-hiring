"""``GET applications/stage-counts/<jobId>`` (U51): the numbers behind the job page's tabs.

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


def stage_counts_url(job_id) -> str:
    return f"{BASE}/applications/stage-counts/{job_id}"


def counts(client, job_id):
    resp = client.get(stage_counts_url(job_id))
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


def test_counting_is_one_grouped_query(w, api):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    fill(w.j1)
    client = api(w.hr)
    counts(client, w.j1.pk)  # warm caches (session, permissions)
    with CaptureQueriesContext(connection) as captured:
        counts(client, w.j1.pk)
    grouped = [q["sql"] for q in captured if "GROUP BY" in q["sql"]]
    assert len(grouped) == 1, grouped  # one grouped count, however many stages the job has


def test_stage_counts_work_on_an_archived_job(w, api):
    fill(w.j1)
    w.j1.state = "archived"
    w.j1.save()
    body = counts(api(w.hr), w.j1.pk)
    assert body["total"] == 12 and body["open"] == 8


# --- who may ask (allowed / denied / other company) -------------------------------------------


@pytest.mark.parametrize("who", ["hr", "rec"])
def test_company_wide_staff_may_count_any_job(w, api, who):
    for job in (w.j1, w.j2, w.jn, w.jp):
        assert counts(api(getattr(w, who)), job.pk)["total"] >= 1


def test_hiring_manager_counts_own_department_and_named_jobs_only(w, api):
    client = api(w.hm)
    assert counts(client, w.j1.pk)["total"] == 1  # department 1
    assert counts(client, w.jn.pk)["total"] == 1  # named hiring manager
    assert_problem(client.get(stage_counts_url(w.j2.pk)), 404, "NOT_FOUND")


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
        assert_problem(client.get(stage_counts_url(job.pk)), 404, "NOT_FOUND")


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


def test_a_visible_job_without_the_read_key_is_403_not_404(w, api, monkeypatch):
    """Visible through the role scope, but neither applications.read nor a panel key on the job."""
    monkeypatch.setattr(
        "apps.applications.views.job_permissions", lambda ctx, job: frozenset({"jobs.view"})
    )
    resp = api(w.hm).get(stage_counts_url(w.j1.pk))
    assert_problem(resp, 403, "FORBIDDEN")


def test_a_user_with_no_key_and_no_seat_is_refused(w, api):
    resp = api(w.nobody).get(stage_counts_url(w.j1.pk))
    assert_problem(resp, 403, "FORBIDDEN")


def test_another_companys_job_is_404_and_leaks_nothing(w, api, foreign):
    client = api(w.hr)
    resp = client.get(stage_counts_url(foreign.job_post_id))
    assert_problem(resp, 404, "NOT_FOUND")
    assert foreign.job_post.title not in resp.content.decode()


def test_a_user_of_another_company_is_refused(w, api, outsider):
    assert_other_company_denied(api(outsider), "get", stage_counts_url(w.j1.pk))


def test_permission_matrix(w, api, outsider):
    assert_permission_matrix(
        stage_counts_url(w.j1.pk),
        "get",
        allowed=[w.hr, w.rec, w.hm, w.panel_user],
        denied=[w.nobody, outsider],
    )


@pytest.mark.parametrize("value", ["not-a-uuid", "1", "00000000-0000-0000-0000-000000000000"])
def test_a_malformed_or_unknown_job_id_is_404(w, api, value):
    resp = api(w.hr).get(f"{BASE}/applications/stage-counts/{value}")
    assert_problem(resp, 404, "NOT_FOUND")


def test_the_job_id_is_required(w, api):
    assert_problem(api(w.hr).get(f"{BASE}/applications/stage-counts"), 404, "NOT_FOUND")


def test_post_is_not_allowed(w, api):
    resp = api(w.hr).post(stage_counts_url(w.j1.pk), {}, format="json")
    assert resp.status_code == 405


def test_anonymous_is_401(anon_api, w):
    assert anon_api.get(stage_counts_url(w.j1.pk)).status_code == 401


# --- the ``open`` filter of the list -----------------------------------------------------------


def listed(client, **params):
    resp = client.get(f"{BASE}/applications", params)
    assert resp.status_code == 200, resp.content[:300]
    return {row["id"] for row in resp.json()["results"]}


def test_open_true_lists_only_open_applications(w, api):
    fill(w.j1)
    client = api(w.hr)
    open_ids = listed(client, job=str(w.j1.pk), open="true")
    assert len(open_ids) == counts(client, w.j1.pk)["open"] == 8  # a1 + 7 open stages
    from apps.applications.models import Application

    assert (
        set(
            map(
                str,
                Application.objects.filter(job_post=w.j1, is_open=True).values_list(
                    "pk", flat=True
                ),
            )
        )
        == open_ids
    )


def test_open_false_lists_hired_and_the_closed_stages(w, api):
    fill(w.j1)
    client = api(w.hr)
    closed_ids = listed(client, job=str(w.j1.pk), open="false")
    body = counts(client, w.j1.pk)
    assert len(closed_ids) == body["total"] - body["open"] == 4
    assert listed(client, job=str(w.j1.pk), open="true").isdisjoint(closed_ids)


def test_open_filter_composes_with_stage_and_job(w, api):
    fill(w.j1)
    fill(w.j2)
    client = api(w.hr)
    assert (
        len(listed(client, job=str(w.j1.pk), stage="applied,screening", open="true")) == 4
    )  # a1 + 2 + 1
    assert listed(client, job=str(w.j1.pk), stage="rejected", open="true") == set()
    assert len(listed(client, job=str(w.j1.pk), stage="rejected", open="false")) == 1


def test_open_filter_is_scoped_for_a_panel_member(w, api):
    ids_open = listed(api(w.panel_user), open="true")
    assert ids_open == {str(w.ap_live.pk)}
    assert listed(api(w.panel_user), open="false") == set()


def test_open_filter_rejects_other_values(w, api):
    resp = api(w.hr).get(f"{BASE}/applications", {"open": "maybe"})
    assert resp.status_code == 400
    assert resp.json()["fieldErrors"]["open"]


def test_a_forged_open_filter_never_widens_scope(w, api, foreign):
    ids_open = listed(api(w.hr), open="true")
    assert str(foreign.pk) not in ids_open
    assert str(foreign.pk) not in listed(api(w.hr), open="false")


def test_export_honours_the_open_filter(w, api):
    fill(w.j1)
    client = api(w.hr)
    for flag, rows in (("true", 8), ("false", 4)):
        resp = client.get(
            f"{BASE}/applications/export",
            {"job": str(w.j1.pk), "open": flag, "format": "csv"},
        )
        assert resp.status_code == 200
        lines = [line for line in resp.content.decode("utf-8-sig").splitlines() if line.strip()]
        assert len(lines) == rows + 1, flag  # header + rows
