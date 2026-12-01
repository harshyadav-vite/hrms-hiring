"""List, detail, answers and unmask: masking by permission, scoping, events (U16 C1)."""

import json

import pytest

from apps.applications.tests.conftest import BASE, SALARY
from core import registries
from core.models import Event
from core.testing.asserts import (
    assert_masked_email,
    assert_masked_phone,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def ids(resp):
    assert resp.status_code == 200, resp.content[:300]
    return {row["id"] for row in resp.json()["results"]}


# --- masking ---------------------------------------------------------------------------------


def test_recruiter_sees_masked_contact_in_list_and_detail(w, api):
    client = api(w.rec)
    row = next(
        r for r in client.get(f"{BASE}/applications").json()["results"] if r["id"] == str(w.a1.pk)
    )
    assert row["contactMasked"] is True
    assert_masked_email(row["email"])
    assert_masked_phone(row["phone"])
    detail = client.get(f"{BASE}/applications/{w.a1.pk}").json()
    assert detail["contactMasked"] is True
    assert_masked_email(detail["email"])
    assert w.a1.candidate.email not in json.dumps(detail)


def test_hr_admin_sees_unmasked_contact_and_detail_open_logs_one_event(w, api):
    client = api(w.hr)
    listing = client.get(f"{BASE}/applications").json()["results"]
    assert next(r for r in listing if r["id"] == str(w.a1.pk))["email"] == w.a1.candidate.email
    assert Event.objects.filter(event_type="pii.contact_viewed").count() == 0  # not per list row
    detail = client.get(f"{BASE}/applications/{w.a1.pk}").json()
    assert detail["email"] == w.a1.candidate.email
    assert detail["phone"] == w.a1.candidate.phone
    events = Event.objects.filter(event_type="pii.contact_viewed")
    assert events.count() == 1
    assert str(events.get().subject_id) == str(w.a1.pk)


def test_masked_viewer_opening_detail_writes_no_contact_event(w, api):
    api(w.rec).get(f"{BASE}/applications/{w.a1.pk}")
    assert Event.objects.filter(event_type="pii.contact_viewed").count() == 0


def test_answers_mask_email_and_phone_answers_for_a_recruiter(w, api):
    body = api(w.rec).get(f"{BASE}/applications/{w.a1.pk}/answers").json()
    assert_masked_email(body["answers"]["qemail"])
    assert_masked_phone(body["answers"]["qphone"])
    full = api(w.hr).get(f"{BASE}/applications/{w.a1.pk}/answers").json()
    assert full["answers"]["qemail"] == w.a1.candidate.email
    assert full["answers"]["qphone"] == w.a1.candidate.phone


@pytest.mark.parametrize("who", ["hr", "rec", "hm"])
def test_compensation_is_absent_from_list_detail_and_answers_for_everyone(w, api, who):
    client = api(getattr(w, who))
    for url in (
        f"{BASE}/applications",
        f"{BASE}/applications/{w.a1.pk}",
        f"{BASE}/applications/{w.a1.pk}/answers",
    ):
        text = client.get(url).content.decode()
        assert SALARY not in text and "9,50,000" not in text, url
    answers = client.get(f"{BASE}/applications/{w.a1.pk}/answers").json()
    assert "qexpectedctc" not in answers["answers"]
    assert answers["sensitiveQuestionIds"] == ["qexpectedctc"]
    assert answers["canUnmask"] is (who == "hr")


# --- unmask compensation ---------------------------------------------------------------------


def test_unmask_needs_the_key_and_a_reason_and_logs_the_reason(w, api):
    url = f"{BASE}/applications/{w.a1.pk}/unmask-compensation"
    assert api(w.rec).post(url, {"reason": "checking the budget"}, format="json").status_code == 403
    client = api(w.hr)
    short = client.post(url, {"reason": "hm"}, format="json")
    assert_problem(short, 400, "VALIDATION_ERROR")
    assert Event.objects.filter(event_type="pii.compensation_unmasked").count() == 0
    ok = client.post(url, {"reason": "Offer budget check"}, format="json")
    assert ok.status_code == 200
    assert ok.json()["answers"] == {"qexpectedctc": SALARY}
    assert ok["Cache-Control"] == "private, no-store"
    event = Event.objects.get(event_type="pii.compensation_unmasked")
    assert event.payload["reason"] == "Offer budget check"
    assert str(event.subject_id) == str(w.a1.pk)
    assert SALARY not in json.dumps(event.payload)


def test_unmask_response_is_never_stored_by_the_idempotency_layer(w, api):
    from core.models import IdempotencyRecord

    url = f"{BASE}/applications/{w.a1.pk}/unmask-compensation"
    api(w.hr).post(url, {"reason": "Offer budget check"}, format="json")
    stored = " ".join(json.dumps(r.response_body) for r in IdempotencyRecord.objects.all())
    assert "9,50,000" not in stored


def test_unmask_other_company_and_unknown_are_404(w, api, foreign, outsider):
    url = f"{BASE}/applications/{foreign.pk}/unmask-compensation"
    assert_problem(
        api(w.hr).post(url, {"reason": "Offer budget check"}, format="json"), 404, "NOT_FOUND"
    )
    assert_other_company_denied(
        api(outsider), "post", f"{BASE}/applications/{w.a1.pk}/unmask-compensation",
        {"reason": "Offer budget check"},
    )  # fmt: skip


# --- scoping ---------------------------------------------------------------------------------


def test_list_scoping_by_role(w, api, tech_admin):
    everything = {str(a.pk) for a in w.all_apps}
    for user in (w.hr, w.rec, tech_admin):
        assert ids(api(user).get(f"{BASE}/applications")) == everything
    assert ids(api(w.hm).get(f"{BASE}/applications")) == {str(w.a1.pk), str(w.an.pk)}


def test_panel_user_sees_only_scheduled_applicants_of_their_panel_job(w, api):
    client = api(w.panel_user)
    assert ids(client.get(f"{BASE}/applications")) == {str(w.ap_live.pk)}
    assert client.get(f"{BASE}/applications/{w.ap_live.pk}").status_code == 200
    for hidden in (w.ap_none, w.ap_cancelled, w.a1, w.a2):
        assert_problem(client.get(f"{BASE}/applications/{hidden.pk}"), 404, "NOT_FOUND")


def test_panel_user_gets_masked_contact_and_no_unmask(w, api):
    detail = api(w.panel_user).get(f"{BASE}/applications/{w.ap_live.pk}").json()
    assert detail["contactMasked"] is True
    assert_masked_email(detail["email"])
    assert detail["can"]["move"] is False and detail["can"]["reject"] is False
    assert detail["can"]["notes"] is True  # a panel-also key


def test_hr_admin_who_is_also_on_a_panel_is_not_downgraded(w, api):
    w.jp.panel.add(w.hr)
    detail = api(w.hr).get(f"{BASE}/applications/{w.ap_none.pk}").json()
    assert detail["contactMasked"] is False


def test_hm_cannot_open_another_departments_application(w, api):
    assert_problem(api(w.hm).get(f"{BASE}/applications/{w.a2.pk}"), 404, "NOT_FOUND")


def test_other_company_denied_on_every_read_endpoint(w, api, outsider, foreign):
    client = api(w.hr)
    for path in (
        f"applications/{foreign.pk}",
        f"applications/{foreign.pk}/answers",
        f"history/application/{foreign.pk}",
        f"applications/board?job={foreign.job_post_id}",
    ):
        assert client.get(f"{BASE}/{path}").status_code == 404, path
    other = api(outsider)
    for path in ("applications", f"applications/{w.a1.pk}", "applications/export", "tags"):
        assert_other_company_denied(other, "get", f"{BASE}/{path}")
    assert str(foreign.pk) not in ids(client.get(f"{BASE}/applications"))


def test_read_permission_matrix(w, api, outsider):
    url = f"{BASE}/applications"
    assert_permission_matrix(
        url, "get", allowed=[w.hr, w.rec, w.hm, w.panel_user], denied=[w.nobody, outsider]
    )


# --- filters ---------------------------------------------------------------------------------


def test_filters_job_stage_department_knockout_search(w, api):
    client = api(w.hr)
    w.a2.knockout_flags = [{"questionId": "q1", "label": "Needs a licence"}]
    w.a2.save()
    assert ids(client.get(f"{BASE}/applications?job={w.j1.pk}")) == {str(w.a1.pk)}
    assert ids(client.get(f"{BASE}/applications?stage=interview")) == {str(w.ap_live.pk)}
    assert ids(client.get(f"{BASE}/applications?department={w.d1.pk}")) == {str(w.a1.pk)}
    assert ids(client.get(f"{BASE}/applications?knockout=true")) == {str(w.a2.pk)}
    assert str(w.a2.pk) not in ids(client.get(f"{BASE}/applications?knockout=false"))
    assert ids(client.get(f"{BASE}/applications?search={w.a1.number}")) == {str(w.a1.pk)}
    assert ids(client.get(f"{BASE}/applications?search={w.a1.candidate.full_name}")) == {
        str(w.a1.pk)
    }
    assert client.get(f"{BASE}/applications?knockout=maybe").status_code == 400


def test_search_on_email_works_only_with_contact_view(w, api):
    needle = w.a1.candidate.email.split("@")[0]
    assert ids(api(w.hr).get(f"{BASE}/applications?search={needle}")) == {str(w.a1.pk)}
    assert ids(api(w.rec).get(f"{BASE}/applications?search={needle}")) == set()
    # by number and name the recruiter still finds the applicant
    assert ids(api(w.rec).get(f"{BASE}/applications?search={w.a1.number}")) == {str(w.a1.pk)}


def test_applied_date_range_and_tag_filter(w, api):
    from apps.applications.factories import ApplicationTagFactory

    ApplicationTagFactory(application=w.a2, tag__company=w.company, tag__name="strong")
    tag_id = w.a2.application_tags.get().tag_id
    client = api(w.hr)
    assert ids(client.get(f"{BASE}/applications?tags={tag_id}")) == {str(w.a2.pk)}
    assert ids(client.get(f"{BASE}/applications?applied_from=2999-01-01")) == set()
    assert len(ids(client.get(f"{BASE}/applications?applied_from=2000-01-01"))) == 6
    row = client.get(f"{BASE}/applications?tags={tag_id}").json()["results"][0]
    assert row["tags"] == [{"id": str(tag_id), "name": "strong"}]


def test_sort_and_page_size_and_bad_sort(w, api):
    client = api(w.hr)
    body = client.get(f"{BASE}/applications?sort=number&pageSize=25").json()
    numbers = [r["number"] for r in body["results"]]
    assert numbers == sorted(numbers)
    assert client.get(f"{BASE}/applications?sort=password").status_code == 400


def test_stage_label_is_staff_text_not_the_internal_key(w, api):
    rows = {r["id"]: r for r in api(w.hr).get(f"{BASE}/applications").json()["results"]}
    assert rows[str(w.ap_live.pk)]["stageLabel"] == "Interview"
    assert rows[str(w.a1.pk)]["stageLabel"] == "Applied"


# --- summary providers -----------------------------------------------------------------------


def test_detail_merges_summary_providers_and_survives_a_broken_one(w, api):
    registries.applicant_summary_fields.register("ptest", lambda app, ctx: {"latestScore": 7.5})
    registries.applicant_summary_fields.register("pbroken", lambda app, ctx: 1 / 0)
    try:
        detail = api(w.hr).get(f"{BASE}/applications/{w.a1.pk}").json()
    finally:
        registries.applicant_summary_fields._items.pop("ptest", None)
        registries.applicant_summary_fields._items.pop("pbroken", None)
    assert detail["summary"]["ptest"] == {"latestScore": 7.5}
    assert "u16Broken" not in detail["summary"] and "pbroken" not in detail["summary"]


def test_detail_carries_resume_and_rejection_info(w, api):
    detail = api(w.hr).get(f"{BASE}/applications/{w.a1.pk}").json()
    assert detail["resume"]["filename"] == "cv.pdf"
    assert detail["hasCompensationAnswers"] is True
    assert detail["rejection"] is None
    assert "statusTokenHash" not in detail and "submittedIp" not in detail


def test_job_options_and_stage_options_are_scoped(w, api):
    hm_jobs = api(w.hm).get(f"{BASE}/applications/job-options").json()["results"]
    assert {j["id"] for j in hm_jobs} == {str(w.j1.pk), str(w.jn.pk)}
    stages = api(w.hr).get(f"{BASE}/applications/stage-options").json()["results"]
    assert [s["value"] for s in stages][:3] == ["applied", "screening", "shortlisted"]
