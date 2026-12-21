"""The candidate's side: status-page section, Confirm / Cannot attend, calendar download (U21 C3)."""

from __future__ import annotations

import datetime as dt

import pytest
from django.db import transaction
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.applications.kernel import rotate_status_token
from apps.candidates import access
from apps.interviews.factories import InterviewFactory
from apps.interviews.models import Interview
from apps.interviews.tests.conftest import soon
from apps.notifications.models import Notification
from core import registries
from core.models import Event
from core.testing.asserts import assert_no_internal_fields, assert_problem

pytestmark = pytest.mark.django_db

SECTION_KEYS = {
    "id",
    "roundName",
    "startsAt",
    "endsAt",
    "mode",
    "venue",
    "meetingUrl",
    "candidateNote",
    "writtenTestFirst",
    "state",
    "response",
    "responseReason",
    "canRespond",
    "icsUrl",
}


@pytest.fixture
def cand(w, anon_api):
    """An interviewing candidate with a live status token and a trusted browser."""
    application = ApplicationFactory(job_post=w.job, stage="interview")
    with transaction.atomic():
        token = rotate_status_token(application)
    anon_api.cookies[access.DEVICE_COOKIE] = access.issue_device(application.candidate.email_hash)
    iv = InterviewFactory(
        application=application,
        starts_at=soon(5),
        sender_id=w.sender.pk,
        candidate_note="Bring your ID",
    )
    return type("Cand", (), {"application": application, "token": token, "iv": iv, "api": anon_api})


def base(c, interview=None) -> str:
    return f"/api/v1/public/applications/{c.token}/interviews/{(interview or c.iv).pk}"


def answer(c, kind, body=None, interview=None, **extra):
    return c.api.post(f"{base(c, interview)}/{kind}", body or {}, format="json", **extra)


# --- the section --------------------------------------------------------------------------


def test_section_provider_is_registered_first_with_the_documented_payload(cand):
    names = [name for name, _ in registries.status_sections.ordered()]
    assert names[0] == "interviews"
    payload = registries.status_sections._items["interviews"][1](cand.application)
    [item] = payload["items"]
    assert set(item) == {
        "id",
        "round_name",
        "starts_at",
        "ends_at",
        "mode",
        "venue",
        "meeting_url",
        "candidate_note",
        "written_test_first",
        "state",
        "response",
        "response_reason",
        "can_respond",
        "ics_url",
    }
    assert item["mode"] == "in_person" and item["venue"] == "Head office, 3rd floor"
    assert item["meeting_url"] == ""
    assert item["candidate_note"] == "Bring your ID"
    assert item["written_test_first"] is True
    assert item["state"] == "scheduled" and item["response"] == "awaiting"
    assert item["can_respond"] is True
    assert item["ics_url"] == f"interviews/{cand.iv.pk}/ics"
    assert_no_internal_fields(payload)


def test_section_is_absent_without_interviews(w):
    application = ApplicationFactory(job_post=w.job, stage="shortlisted")
    fn = registries.status_sections._items["interviews"][1]
    assert fn(application) is None


def test_cancelled_and_postponed_show_and_cannot_be_answered(cand):
    cand.iv.state = "cancelled"
    cand.iv.save()
    second = InterviewFactory(application=cand.application, round_no=2, state="postponed")
    fn = registries.status_sections._items["interviews"][1]
    items = {i["id"]: i for i in fn(cand.application)["items"]}
    assert items[str(cand.iv.pk)]["state"] == "cancelled"
    assert items[str(second.pk)]["state"] == "postponed"
    assert not any(i["can_respond"] for i in items.values())


def test_completed_interviews_are_not_shown(cand):
    cand.iv.state = "completed"
    cand.iv.save()
    fn = registries.status_sections._items["interviews"][1]
    assert fn(cand.application) is None


# --- confirm ------------------------------------------------------------------------------


def test_confirm_records_time_ip_and_returns_the_section(cand):
    resp = answer(cand, "confirm", REMOTE_ADDR="203.0.113.7")
    assert resp.status_code == 200, resp.content
    [item] = resp.json()["items"]
    assert set(item) == SECTION_KEYS
    assert item["response"] == "confirmed" and item["canRespond"] is False
    assert_no_internal_fields(resp.json())
    cand.iv.refresh_from_db()
    assert cand.iv.candidate_response == "confirmed" and cand.iv.response_source == "candidate"
    assert cand.iv.responded_at is not None and cand.iv.responded_ip == "203.0.113.7"
    event = Event.objects.get(event_type="interviews.interview.candidate_responded")
    assert event.payload["response"] == "confirmed" and event.subject_id == cand.iv.pk
    assert resp["Cache-Control"] == "no-store"


def test_confirm_twice_is_idempotent(cand):
    first = answer(cand, "confirm")
    stamp = Interview.objects.get(pk=cand.iv.pk).responded_at
    second = answer(cand, "confirm")
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert Interview.objects.get(pk=cand.iv.pk).responded_at == stamp
    assert Event.objects.filter(event_type="interviews.interview.candidate_responded").count() == 1


def test_confirm_with_the_same_key_is_a_no_op_and_stores_no_token_path(cand):
    """M1: the idempotency store would keep the request path (the raw status token) for 24 h, so
    the public answers opt out; a repeat is the service no-op instead."""
    from core.models import IdempotencyRecord

    a = answer(cand, "confirm", HTTP_IDEMPOTENCY_KEY="u21-confirm-01")
    b = answer(cand, "confirm", HTTP_IDEMPOTENCY_KEY="u21-confirm-01")
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    assert Event.objects.filter(event_type="interviews.interview.candidate_responded").count() == 1
    second = InterviewFactory(
        application=cand.application, round_no=2, starts_at=soon(6), sender_id=cand.iv.sender_id
    )
    decline = answer(
        cand, "decline", {"reason": "x"}, interview=second, HTTP_IDEMPOTENCY_KEY="u21-decline-01"
    )
    assert decline.status_code == 200
    assert not IdempotencyRecord.objects.filter(path__contains=cand.token).exists()
    assert not IdempotencyRecord.objects.filter(path__contains="/public/applications/").exists()


def test_a_staff_note_never_reaches_the_candidate(cand):
    """L1: a phone-in decline stores what staff typed as an internal note."""
    cand.iv.candidate_response = "declined"
    cand.iv.response_reason = "Staff: sounded unsure, call back"
    cand.iv.response_source = "staff"
    cand.iv.responded_at = timezone.now()
    cand.iv.save()
    section = registries.status_sections._items["interviews"][1](cand.application)
    [item] = section["items"]
    assert item["response"] == "declined" and item["response_reason"] == ""
    assert "sounded unsure" not in str(section)


# --- decline ------------------------------------------------------------------------------


def test_decline_needs_a_reason(cand):
    resp = answer(cand, "decline", {"reason": " "})
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "reason" in body["fieldErrors"]
    assert answer(cand, "decline", {}).status_code == 400
    assert Interview.objects.get(pk=cand.iv.pk).candidate_response == "awaiting"


def test_decline_records_the_reason_and_notifies_the_jobs_recruiters(w, cand):
    resp = answer(cand, "decline", {"reason": "Family emergency"})
    assert resp.status_code == 200, resp.content
    [item] = resp.json()["items"]
    assert item["response"] == "declined" and item["responseReason"] == "Family emergency"
    assert_no_internal_fields(resp.json())
    cand.iv.refresh_from_db()
    assert cand.iv.candidate_response == "declined" and cand.iv.responded_ip
    notes = Notification.objects.filter(type="interview.declined")
    assert [n.user_id for n in notes] == [w.rec.pk]
    assert "Family emergency" in notes[0].body and cand.application.number in notes[0].body
    assert "/interviews" in notes[0].link


def test_decline_without_job_recruiters_goes_to_everyone_who_manages_interviews(w, cand):
    w.job.recruiters.clear()
    answer(cand, "decline", {"reason": "No longer interested"})
    recipients = {n.user_id for n in Notification.objects.filter(type="interview.declined")}
    assert w.hr.pk in recipients and w.rec.pk in recipients
    assert w.hm.pk not in recipients and w.panel_user.pk not in recipients


def test_decline_twice_is_idempotent_and_notifies_once(cand):
    answer(cand, "decline", {"reason": "Family emergency"})
    again = answer(cand, "decline", {"reason": "Family emergency"})
    assert again.status_code == 200
    assert Notification.objects.filter(type="interview.declined").count() == 1
    assert Event.objects.filter(event_type="interviews.interview.candidate_responded").count() == 1


def test_an_answer_is_final_for_the_candidate(cand):
    answer(cand, "confirm")
    resp = answer(cand, "decline", {"reason": "Changed my mind"})
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert Interview.objects.get(pk=cand.iv.pk).candidate_response == "confirmed"
    other = InterviewFactory(application=cand.application, round_no=2, starts_at=soon(6))
    answer(cand, "decline", {"reason": "Busy"}, interview=other)
    assert_problem(answer(cand, "confirm", interview=other), 409, "STATE_NOT_ALLOWED")


def test_a_reschedule_lets_the_candidate_answer_again(w, api, cand):
    answer(cand, "decline", {"reason": "Busy that day"})
    resp = api(w.rec).patch(
        f"/api/v1/c/vdtc/interviews/{cand.iv.pk}",
        {"startsAt": soon(9).isoformat()},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert answer(cand, "confirm").status_code == 200
    assert Interview.objects.get(pk=cand.iv.pk).candidate_response == "confirmed"


def test_a_second_decline_after_a_reschedule_notifies_again(w, api, cand):
    answer(cand, "decline", {"reason": "Busy that day"})
    api(w.rec).patch(
        f"/api/v1/c/vdtc/interviews/{cand.iv.pk}", {"startsAt": soon(9).isoformat()}, format="json"
    )
    answer(cand, "decline", {"reason": "Busy again"})
    assert Notification.objects.filter(type="interview.declined").count() == 2


@pytest.mark.parametrize("kind", ["confirm", "decline"])
def test_cannot_answer_a_past_cancelled_or_postponed_interview(cand, kind):
    body = {"reason": "x"}
    cand.iv.starts_at = timezone.now() - dt.timedelta(hours=1)
    cand.iv.save()
    assert_problem(answer(cand, kind, body), 409, "STATE_NOT_ALLOWED")
    for state in ("cancelled", "postponed"):
        cand.iv.starts_at = soon(5)
        cand.iv.state = state
        cand.iv.save()
        assert_problem(answer(cand, kind, body), 409, "STATE_NOT_ALLOWED")
    assert Interview.objects.get(pk=cand.iv.pk).candidate_response == "awaiting"


def test_cannot_answer_for_a_closed_application(cand):
    cand.application.stage = "rejected"
    cand.application.stage_before_rejection = "interview"
    cand.application.is_open = False
    cand.application.save()
    assert_problem(answer(cand, "confirm"), 409, "STATE_NOT_ALLOWED")


# --- access -------------------------------------------------------------------------------


def test_wrong_token_is_404_for_every_endpoint(cand):
    url = f"/api/v1/public/applications/not-a-real-token/interviews/{cand.iv.pk}"
    assert_problem(cand.api.get(f"{url}/ics"), 404, "NOT_FOUND")
    assert_problem(cand.api.post(f"{url}/confirm", {}, format="json"), 404, "NOT_FOUND")
    assert_problem(
        cand.api.post(f"{url}/decline", {"reason": "x"}, format="json"), 404, "NOT_FOUND"
    )


def test_a_replaced_token_is_404(cand):
    with transaction.atomic():
        rotate_status_token(cand.application)  # the old link stops working
    assert_problem(answer(cand, "confirm"), 404, "NOT_FOUND")
    assert_problem(cand.api.get(f"{base(cand)}/ics"), 404, "NOT_FOUND")


def test_another_candidates_interview_id_is_404(w, cand):
    stranger = InterviewFactory(
        application=ApplicationFactory(job_post=w.job, stage="interview"), starts_at=soon(5)
    )
    assert_problem(answer(cand, "confirm", interview=stranger), 404, "NOT_FOUND")
    assert Interview.objects.get(pk=stranger.pk).candidate_response == "awaiting"


def test_an_untrusted_browser_needs_the_code(cand, anon_api):
    anon_api.cookies.clear()
    resp = anon_api.post(f"{base(cand)}/confirm", {}, format="json")
    body = assert_problem(resp, 401, "OTP_REQUIRED")
    assert body["maskedEmail"].endswith("****@" + cand.application.candidate.email.split("@")[1])
    assert_problem(anon_api.get(f"{base(cand)}/ics"), 401, "OTP_REQUIRED")
    assert Interview.objects.get(pk=cand.iv.pk).candidate_response == "awaiting"


def test_a_device_trusted_for_another_email_is_refused(w, cand, anon_api):
    other = ApplicationFactory(job_post=w.job)
    anon_api.cookies[access.DEVICE_COOKIE] = access.issue_device(other.candidate.email_hash)
    assert_problem(answer(cand, "confirm"), 401, "OTP_REQUIRED")


# --- calendar file ------------------------------------------------------------------------


def test_ics_download_is_the_invitation_event(cand):
    resp = cand.api.get(f"{base(cand)}/ics")
    assert resp.status_code == 200
    assert resp["Content-Type"].startswith("text/calendar")
    assert "attachment" in resp["Content-Disposition"]
    text = resp.content.decode()
    assert "METHOD:REQUEST" in text and f"UID:{cand.iv.pk}@hrms" in text
    assert "TZID:Asia/Kolkata" in text and "ORGANIZER:mailto:hr@vdtc.co.in" in text
    assert "Bring your ID" in text
    assert_no_internal_fields({"ics": text})


def test_ics_download_of_a_cancelled_interview_is_a_cancellation(cand):
    cand.iv.state = "cancelled"
    cand.iv.sequence = 3
    cand.iv.save()
    text = cand.api.get(f"{base(cand)}/ics").content.decode()
    assert "METHOD:CANCEL" in text and "STATUS:CANCELLED" in text and "SEQUENCE:3" in text


# --- reason lists (U54) ---------------------------------------------------------------------


def test_decline_over_500_characters_is_a_400_not_a_cut(cand):
    body = assert_problem(answer(cand, "decline", {"reason": "z" * 501}), 400, "VALIDATION_ERROR")
    assert "reason" in body["fieldErrors"]
    assert Interview.objects.get(pk=cand.iv.pk).candidate_response == "awaiting"
    assert answer(cand, "decline", {"reason": "z" * 500}).status_code == 200


def test_decline_event_records_reason_source(company, cand):
    from apps.masters.models import ReasonOption

    ReasonOption.objects.create(company=company, category="interview_cant_attend", label="Unwell")
    answer(cand, "decline", {"reason": "Unwell"})
    event = Event.objects.get(event_type="interviews.interview.candidate_responded")
    assert event.payload["reason_source"] == "list"


def test_confirm_event_has_no_reason_source_key(cand):
    assert answer(cand, "confirm").status_code == 200
    event = Event.objects.get(event_type="interviews.interview.candidate_responded")
    assert "reason_source" not in event.payload


def test_an_inactive_company_does_not_offer_confirm_or_decline(cand):
    """U61 (AS-281): the card says it cannot be answered, as the server will refuse it."""
    from apps.applications.models import Application

    section = registries.status_sections._items["interviews"][1]
    assert section(cand.application)["items"][0]["can_respond"] is True
    cand.application.company.__class__.objects.filter(pk=cand.application.company_id).update(
        status="inactive"
    )
    fresh = Application.objects.select_related("company", "job_post").get(pk=cand.application.pk)
    assert section(fresh)["items"][0]["can_respond"] is False
    assert answer(cand, "confirm").status_code == 409
