"""The candidate's other applications in every company (G02, AS-04) and the drawer's blacklist flag
(U23 C3)."""

import json

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Answer, Application, Note
from apps.applications.tests.conftest import BASE
from apps.blacklist.factories import BlacklistEntryFactory
from apps.candidates.factories import CandidateFactory
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import member
from apps.stages.factories import PipelineStageFactory
from core.models import Event
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

AS_04_KEYS = {"companyName", "companySlug", "jobTitle", "number", "stageLabel", "appliedAt"}


@pytest.fixture
def history(w, other_company):
    """One candidate with two VDTC applications (a1 and a second one) and two at Vite."""
    candidate = w.a1.candidate
    vdtc_other = ApplicationFactory(job_post=w.j2, candidate=candidate, stage="screening")
    vite_job = JobPostFactory(company=other_company, state="published", title="Tax Analyst")
    vite_stage = PipelineStageFactory(company=other_company, name="Partner round")
    vite_one = ApplicationFactory(job_post=vite_job, candidate=candidate, stage="shortlisted")
    vite_two = ApplicationFactory(
        job_post=JobPostFactory(company=other_company, state="published", title="Tax Senior"),
        candidate=candidate,
        stage=f"custom:{vite_stage.pk}",
    )
    # secrets of the other company that must never travel
    Answer.objects.create(application=vite_one, question_id="qsecret", value="VITE-SECRET-ANSWER")
    Note.objects.create(application=vite_one, body="VITE-SECRET-NOTE", author=member(other_company))
    return {
        "candidate": candidate,
        "vdtc_other": vdtc_other,
        "vite_one": vite_one,
        "vite_two": vite_two,
        "vite_job": vite_job,
        "vite_stage": vite_stage,
    }


def other(client, application):
    resp = client.get(f"{BASE}/applications/{application.pk}/other-applications")
    assert resp.status_code == 200, resp.content
    return resp.json()["results"]


def test_vdtc_viewer_sees_the_other_companys_rows_with_exactly_the_as04_fields(w, api, history):
    rows = other(api(w.hr), w.a1)
    assert len(rows) == 3  # the second VDTC application and the two at Vite
    for row in rows:
        assert set(row) == AS_04_KEYS  # strict allow-list: nothing else, ever
    vite = {r["number"]: r for r in rows if r["companySlug"] == "vite"}
    one = vite[history["vite_one"].number]
    assert one["companyName"] == "Vite Knowledge Pvt. Ltd."
    assert one["jobTitle"] == "Tax Analyst" and one["stageLabel"] == "Shortlisted"
    assert one["appliedAt"].endswith("Z")
    two = vite[history["vite_two"].number]
    # another company's internal stage name is not shown: the candidate-facing label is (L1)
    assert two["stageLabel"] == "Under review"
    same = next(r for r in rows if r["companySlug"] == "vdtc")
    assert same["number"] == history["vdtc_other"].number and same["stageLabel"] == "Screening"
    assert w.a1.number not in {r["number"] for r in rows}


def test_a_custom_stage_name_shows_only_in_its_own_company(w, api, history, other_company):
    own = PipelineStageFactory(company=w.a1.company, name="Own review round")
    ApplicationFactory(
        job_post=JobPostFactory(company=w.a1.company, state="published"),
        candidate=history["candidate"],
        stage=f"custom:{own.pk}",
    )
    rows = other(api(w.hr), w.a1)
    assert "Own review round" in {r["stageLabel"] for r in rows}
    assert "Partner round" not in json.dumps(rows)
    vite_hr = member(other_company, ["hr_admin"])
    resp = api(vite_hr).get(
        f"/api/v1/c/vite/applications/{history['vite_two'].pk}/other-applications"
    )
    labels = {r["stageLabel"] for r in resp.json()["results"]}
    assert "Own review round" not in labels  # VDTC's internal name is hidden from Vite


def test_nothing_else_of_the_other_company_leaks(w, api, history):
    text = json.dumps(other(api(w.hr), w.a1))
    for secret in (
        "VITE-SECRET-ANSWER",
        "VITE-SECRET-NOTE",
        str(history["vite_one"].pk),
        str(history["vite_two"].pk),
        str(history["vite_job"].pk),
        str(history["vite_stage"].pk),
        str(history["vite_one"].company_id),
        history["candidate"].email,
        history["candidate"].phone,
        history["candidate"].full_name,
    ):
        assert secret not in text, secret


def test_a_candidate_with_no_other_applications_gets_an_empty_list(w, api):
    assert other(api(w.hr), w.a2) == []


def test_it_works_from_the_other_company_too_and_is_scoped_to_the_url_company(
    w, api, history, other_company
):
    vite_hr = member(other_company, ["hr_admin"])
    rows = (
        api(vite_hr)
        .get(f"/api/v1/c/vite/applications/{history['vite_one'].pk}/other-applications")
        .json()["results"]
    )
    assert {r["companySlug"] for r in rows} == {"vdtc", "vite"}
    assert w.a1.number in {r["number"] for r in rows}


def test_a_viewer_who_cannot_see_the_current_application_gets_404(w, api, history, outsider):
    # a hiring manager of department 1 does not see an application of a department 2 job
    assert_problem(
        api(w.hm).get(f"{BASE}/applications/{w.a2.pk}/other-applications"), 404, "NOT_FOUND"
    )
    assert_problem(
        api(w.nobody).get(f"{BASE}/applications/{w.a1.pk}/other-applications"), 403, "FORBIDDEN"
    )
    # a panel member sees an application only with a live interview
    assert_problem(
        api(w.panel_user).get(f"{BASE}/applications/{w.ap_none.pk}/other-applications"),
        404,
        "NOT_FOUND",
    )
    assert_other_company_denied(
        api(outsider), "get", f"{BASE}/applications/{w.a1.pk}/other-applications"
    )


def test_permissions(w, api):
    url = f"{BASE}/applications/{w.a1.pk}/other-applications"
    assert_permission_matrix(url, "get", allowed=[w.hr, w.rec, w.hm], denied=[w.nobody])
    live = f"{BASE}/applications/{w.ap_live.pk}/other-applications"
    assert api(w.panel_user).get(live).status_code == 200  # read_panel on a panel job


def test_every_call_records_an_event_on_the_current_application(w, api, history):
    client = api(w.hr)
    other(client, w.a1)
    other(client, w.a1)
    events = Event.objects.filter(
        event_type="applications.other_applications.viewed", subject_id=w.a1.pk
    )
    assert events.count() == 2
    assert events.first().payload == {"count": 3}
    assert events.first().company.slug == "vdtc"


def test_the_list_is_read_only_and_does_not_change_anything(w, api, history):
    before = Application.objects.count()
    other(api(w.hr), w.a1)
    assert Application.objects.count() == before
    resp = api(w.hr).post(f"{BASE}/applications/{w.a1.pk}/other-applications", {}, format="json")
    assert resp.status_code == 405


# --- the drawer's "Already blacklisted" flag (server side, instead of a client cache) --------


def detail(client, application):
    return client.get(f"{BASE}/applications/{application.pk}").json()


def test_detail_carries_a_blacklisted_flag_for_blacklist_managers_only(w, api):
    assert detail(api(w.hr), w.a1)["blacklisted"] is False
    assert detail(api(w.rec), w.a1)["blacklisted"] is None  # unknown, reveals nothing
    assert detail(api(w.hm), w.a1)["blacklisted"] is None
    BlacklistEntryFactory(email=w.a1.candidate.email)
    assert detail(api(w.hr), w.a1)["blacklisted"] is True
    assert detail(api(w.rec), w.a1)["blacklisted"] is None


def test_the_flag_follows_phone_matches_and_removal(w, api):
    candidate = CandidateFactory(phone="+919876500011")
    app = ApplicationFactory(job_post=w.j1, candidate=candidate)
    entry = BlacklistEntryFactory(email=None, phone="+919876500011")
    assert detail(api(w.hr), app)["blacklisted"] is True
    from django.utils import timezone

    entry.removed_at = timezone.now()
    entry.removed_by = w.hr
    entry.remove_reason = "Cleared on appeal"
    entry.save()
    assert detail(api(w.hr), app)["blacklisted"] is False


def test_rate_limit_is_60_a_minute_per_user_so_events_cannot_be_flooded(w, api):
    client = api(w.hr)
    url = f"{BASE}/applications/{w.a2.pk}/other-applications"
    for _ in range(60):
        assert client.get(url).status_code == 200
    assert_problem(client.get(url), 429, "RATE_LIMITED")
    assert Event.objects.filter(event_type="applications.other_applications.viewed").count() == 60
    assert api(w.rec).get(url).status_code == 200  # another user is unaffected
