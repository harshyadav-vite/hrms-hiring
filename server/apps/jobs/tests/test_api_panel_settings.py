"""Panel / scoring / rounds and settings endpoints (C2) and the `panel` readiness provider."""

import decimal

import pytest

from apps.companies.models import SenderAddress
from apps.interviews.factories import InterviewDecisionFactory, InterviewFactory
from apps.jobs.factories import JobPostFactory
from apps.jobs.kernel import job_readiness_missing
from apps.jobs.models import JobPost, JobReview
from apps.masters.models import Department
from apps.requisitions.factories import member
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/jobs"


def make_job(company, **kwargs):
    kwargs.setdefault("state", "draft")
    return JobPostFactory(company=company, **kwargs)


def panel_body(users, score=10, rounds=None, **extra):
    return {
        "panelIds": [str(u.pk) for u in users],
        "scoreMax": score,
        "rounds": rounds or [{"name": "Interview"}],
        **extra,
    }


@pytest.fixture
def people(company):
    return [member(company, ["panel_member"]) for _ in range(3)]


# --- permission matrix ---------------------------------------------------------------------


def test_panel_and_settings_permission_matrix(
    company, department, hr_admin, recruiter, hiring_manager, panel_user, outsider, people
):
    job = make_job(company, requisition__department=department)
    panel_url, settings_url = f"{BASE}/{job.pk}/panel", f"{BASE}/{job.pk}/settings"
    assert_permission_matrix(
        panel_url,
        "put",
        allowed=[hr_admin, recruiter, hiring_manager],
        denied=[outsider],
        data_factory=lambda u: panel_body(people[:2]),
    )
    assert_permission_matrix(
        settings_url,
        "patch",
        allowed=[hr_admin, recruiter, hiring_manager],
        denied=[outsider],
        data_factory=lambda u: {"visibility": "internal"},
    )
    # a panel_member role has no jobs.create at all
    for url, method, data in (
        (panel_url, "put", panel_body(people[:2])),
        (settings_url, "patch", {}),
    ):
        assert_permission_matrix(
            url, method, allowed=[], denied=[panel_user], data_factory=lambda u, d=data: d
        )


def test_other_company_and_scope_denied(company, department, other_company, outsider, api, people):
    job = make_job(company, requisition__department=department)
    client = api(outsider)
    assert_other_company_denied(client, "put", f"{BASE}/{job.pk}/panel", panel_body(people[:2]))
    assert_other_company_denied(
        client, "patch", f"{BASE}/{job.pk}/settings", {"visibility": "internal"}
    )
    # the same user inside THEIR company still cannot reach vdtc's job
    assert_problem(
        client.put(f"/api/v1/c/vite/jobs/{job.pk}/panel", panel_body(people[:2]), format="json"),
        404,
        "NOT_FOUND",
    )


def test_a_hiring_manager_on_another_departments_panel_cannot_edit_it(
    company, department, api, people
):
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = member(company, ["hiring_manager"], departments=[other])
    job = make_job(company, requisition__department=department, panel=[hm, people[0]])
    client = api(hm)
    assert_problem(
        client.put(f"{BASE}/{job.pk}/panel", panel_body(people[:2]), format="json"),
        403,
        "FORBIDDEN",
    )
    assert_problem(
        client.patch(f"{BASE}/{job.pk}/settings", {"visibility": "internal"}, format="json"),
        403,
        "FORBIDDEN",
    )


# --- panel ---------------------------------------------------------------------------------


def test_set_panel_scale_and_rounds(company, hr_admin, api, people):
    job = make_job(company, panel=[])
    resp = api(hr_admin).put(
        f"{BASE}/{job.pk}/panel",
        panel_body(
            people[:2], score=5, rounds=[{"name": " Technical "}, {"no": 9, "name": "Partner"}]
        ),
        format="json",
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert {p["id"] for p in body["panel"]} == {str(u.pk) for u in people[:2]}
    assert body["scoreMax"] == 5
    assert body["rounds"] == [
        {"no": 1, "name": "Technical"},
        {"no": 2, "name": "Partner"},
    ]  # renumbered
    assert (
        body["readiness"]["missing"] == []
    )  # PANEL_MISSING cleared (other providers add none yet)
    event = Event.objects.get(event_type="jobs.job.panel_changed", subject_id=job.pk)
    assert event.payload["before"]["panel"] == [] and len(event.payload["after"]["panel"]) == 2


def test_the_panel_needs_two_active_people_of_this_company(
    company, other_company, hr_admin, api, people
):
    job = make_job(company, panel=[])
    client = api(hr_admin)
    one = client.put(f"{BASE}/{job.pk}/panel", panel_body(people[:1]), format="json")
    assert_problem(one, 400, "VALIDATION_ERROR")
    assert "panelIds" in one.json()["fieldErrors"]
    stranger = member(other_company, ["recruiter"])
    foreign = client.put(f"{BASE}/{job.pk}/panel", panel_body([people[0], stranger]), format="json")
    assert_problem(foreign, 400, "VALIDATION_ERROR")
    people[1].status = "inactive"
    people[1].save()
    inactive = client.put(f"{BASE}/{job.pk}/panel", panel_body(people[:2]), format="json")
    assert_problem(inactive, 400, "VALIDATION_ERROR")
    # the same person twice is one person
    dup = client.put(f"{BASE}/{job.pk}/panel", panel_body([people[0], people[0]]), format="json")
    assert_problem(dup, 400, "VALIDATION_ERROR")
    assert job.panel.count() == 0


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"scoreMax": 0}, "scoreMax"),
        ({"scoreMax": -3}, "scoreMax"),
        ({"scoreMax": 1001}, "scoreMax"),
        ({"scoreMax": "7.25"}, "scoreMax"),
        ({"rounds": []}, "rounds"),
        ({"rounds": [{"name": "A"}, {"name": "a"}]}, "rounds"),
        ({"rounds": [{"name": " "}]}, "rounds"),
        ({"rounds": [{"name": "R"}] * 11}, "rounds"),
    ],
)
def test_scale_and_round_validation(company, hr_admin, api, people, payload, field):
    job = make_job(company)
    body = {**panel_body(people[:2]), **payload}
    resp = api(hr_admin).put(f"{BASE}/{job.pk}/panel", body, format="json")
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert field in resp.json()["fieldErrors"]


def test_a_round_with_interviews_and_scores_cannot_be_dropped(
    company, department, hr_admin, api, people
):
    job = make_job(company, requisition__department=department, state="published")
    JobPost.objects.filter(pk=job.pk).update(
        rounds=[{"no": 1, "name": "A"}, {"no": 2, "name": "B"}]
    )
    InterviewFactory(application__job_post=job, round_no=2)
    client = api(hr_admin)
    gone = client.put(
        f"{BASE}/{job.pk}/panel", panel_body(people[:2], rounds=[{"name": "A"}]), format="json"
    )
    assert_problem(gone, 400, "VALIDATION_ERROR")
    assert "rounds" in gone.json()["fieldErrors"]
    decision = InterviewDecisionFactory(
        interview__application__job_post=job, score=decimal.Decimal("8.0")
    )
    assert decision.score == 8
    low = client.put(
        f"{BASE}/{job.pk}/panel",
        panel_body(people[:2], score=5, rounds=[{"name": "A"}, {"name": "B"}]),
        format="json",
    )
    assert_problem(low, 400, "VALIDATION_ERROR")
    assert "scoreMax" in low.json()["fieldErrors"]
    ok = client.put(
        f"{BASE}/{job.pk}/panel",
        panel_body(people[:2], score=8, rounds=[{"name": "A"}, {"name": "B"}, {"name": "C"}]),
        format="json",
    )
    assert ok.status_code == 200


def test_panel_edits_of_a_live_post_are_logged_and_do_not_send_it_back(
    company, hr_admin, api, people
):
    job = make_job(company, state="published")
    resp = api(hr_admin).put(f"{BASE}/{job.pk}/panel", panel_body(people[:2]), format="json")
    assert resp.status_code == 200 and resp.json()["state"] == "published"
    assert not JobReview.objects.filter(job_post=job).exists()
    assert_event("jobs.job.panel_changed", subject=job)


def test_panel_stale_write_and_locked_states(company, hr_admin, api, people):
    job = make_job(company)
    client = api(hr_admin)
    seen = client.get(f"{BASE}/{job.pk}").json()["updatedAt"]
    assert (
        client.put(
            f"{BASE}/{job.pk}/panel", panel_body(people[:2], expectedUpdatedAt=seen), format="json"
        ).status_code
        == 200
    )
    assert_problem(
        client.put(
            f"{BASE}/{job.pk}/panel", panel_body(people[:3], expectedUpdatedAt=seen), format="json"
        ),
        409,
        "STALE_WRITE",
    )
    review = make_job(company, state="in_review")
    assert_problem(
        client.put(f"{BASE}/{review.pk}/panel", panel_body(people[:2]), format="json"),
        409,
        "STATE_NOT_ALLOWED",
    )


def test_panel_readiness_provider_reports_panel_missing(company):
    ready = make_job(company)  # factory seats two active members
    assert "PANEL_MISSING" not in job_readiness_missing(ready)
    short = make_job(company, panel=[member(company, ["panel_member"])])
    assert job_readiness_missing(short) == ["PANEL_MISSING"]
    inactive = make_job(company)
    first = inactive.panel.first()
    first.status = "inactive"
    first.save()
    assert job_readiness_missing(inactive) == ["PANEL_MISSING"]


def test_detail_reports_missing_panel(company, hr_admin, api):
    job = make_job(company, panel=[])
    body = api(hr_admin).get(f"{BASE}/{job.pk}").json()
    assert body["readiness"]["ready"] is False and "PANEL_MISSING" in body["readiness"]["missing"]


# --- settings ------------------------------------------------------------------------------


def sender(company, email="hr@vdtc.co.in", **kwargs):
    return SenderAddress.objects.create(company=company, from_name="HR", from_email=email, **kwargs)


def test_settings_roundtrip(company, hr_admin, api):
    job = make_job(company)
    s = sender(company)
    resp = api(hr_admin).patch(
        f"{BASE}/{job.pk}/settings",
        {
            "defaultSenderId": str(s.pk),
            "visibility": "link_only",
            "oneApplicationPerEmail": False,
            "confirmationMessage": "  Thanks for applying.  ",
        },
        format="json",
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["defaultSenderId"] == str(s.pk) and body["visibility"] == "link_only"
    assert (
        body["oneApplicationPerEmail"] is False
        and body["confirmationMessage"] == "Thanks for applying."
    )
    event = Event.objects.get(event_type="jobs.job.settings_changed", subject_id=job.pk)
    assert event.payload["after"]["visibility"] == "link_only"
    # clearing the sender
    assert (
        api(hr_admin)
        .patch(f"{BASE}/{job.pk}/settings", {"defaultSenderId": None}, format="json")
        .json()["defaultSenderId"]
        is None
    )


def test_default_sender_must_be_an_active_sender_of_this_company(
    company, other_company, hr_admin, api
):
    job = make_job(company)
    foreign = sender(other_company, "hr@vite.co.in")
    off = sender(company, "old@vdtc.co.in", status="inactive")
    client = api(hr_admin)
    for bad in (foreign, off):
        resp = client.patch(
            f"{BASE}/{job.pk}/settings", {"defaultSenderId": str(bad.pk)}, format="json"
        )
        assert_problem(resp, 400, "VALIDATION_ERROR")
        assert "defaultSenderId" in resp.json()["fieldErrors"]
    assert_problem(
        client.patch(f"{BASE}/{job.pk}/settings", {"visibility": "everyone"}, format="json"),
        400,
        "VALIDATION_ERROR",
    )


def test_settings_edits_of_a_live_post_do_not_send_it_back(company, hr_admin, api):
    job = make_job(company, state="published")
    resp = api(hr_admin).patch(
        f"{BASE}/{job.pk}/settings", {"confirmationMessage": "Hello"}, format="json"
    )
    assert resp.status_code == 200 and resp.json()["state"] == "published"
    assert not JobReview.objects.filter(job_post=job).exists()


def test_an_unknown_job_is_404_before_the_body_is_judged(hr_admin, api):
    missing = "00000000-0000-4000-8000-00000000beef"
    assert_problem(
        api(hr_admin).put(f"{BASE}/{missing}/panel", {}, format="json"), 404, "NOT_FOUND"
    )
