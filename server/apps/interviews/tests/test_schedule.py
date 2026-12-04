"""Scheduling one interview and a day of slots (U21 C1)."""

from __future__ import annotations

import datetime as dt

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.models import StageMove
from apps.interviews.models import Interview, InterviewBatch
from apps.interviews.tests.conftest import BASE, iso, post, schedule_body, soon
from apps.jobs.factories import JobPostFactory
from apps.stages.factories import PipelineStageFactory
from core.messaging.ics import IcsEvent, build_ics
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_no_internal_fields,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def url(application) -> str:
    return f"applications/{application.pk}/interviews"


def ics_of(message) -> str:
    event = IcsEvent.from_json(message.ics)
    return build_ics(event, organizer_email="hr@vdtc.co.in").decode()


# --- single -------------------------------------------------------------------------------


def test_schedule_moves_to_interview_and_emails_the_invitation(w, api, mail_outbox, on_commit):
    with on_commit():
        resp = post(api(w.rec), url(w.short), schedule_body(senderId=str(w.sender.pk)))
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["state"] == "scheduled" and body["response"] == "awaiting"
    assert body["roundName"] == "Technical" and body["number"] == w.short.number
    w.short.refresh_from_db()
    assert w.short.stage == "interview"
    move = StageMove.objects.filter(application=w.short, to_stage="interview").get()
    assert move.source == "interviews.schedule"
    interview = Interview.objects.get(pk=body["id"])
    assert interview.invited_at is not None and interview.sequence == 0
    assert interview.sender_id == w.sender.pk
    [message] = mail_outbox.for_type("interview_invitation")
    assert message.application_id == w.short.pk and message.sender_id == w.sender.pk
    assert message.to == [w.short.candidate.email] and message.triggered_by_id == w.rec.pk
    assert message.ics and message.ics["uid"] == f"{interview.pk}@hrms"
    assert f"#interview-{interview.pk}" in message.body_html  # the status link, at the card
    assert_event("interviews.interview.scheduled", subject=interview)


def test_invitation_ics_is_ist_with_a_stable_uid_and_request_method(w, api, mail_outbox):
    starts = soon(days=6, hour=4)  # 04:00 UTC = 09:30 IST
    post(api(w.rec), url(w.short), schedule_body(starts, durationMinutes=45))
    [message] = mail_outbox.for_type("interview_invitation")
    text = ics_of(message)
    interview = Interview.objects.get(application=w.short)
    assert "METHOD:REQUEST" in text and "STATUS:CONFIRMED" in text
    assert "TZID:Asia/Kolkata" in text
    assert f"UID:{interview.pk}@hrms" in text
    assert (
        f"DTSTART;TZID=Asia/Kolkata:{starts.astimezone(dt.UTC).strftime('%Y%m%d')}T093000" in text
    )
    assert "DTEND;TZID=Asia/Kolkata:" in text and "T101500" in text
    assert "SEQUENCE:0" in text
    assert "LOCATION:Head office\\, 3rd floor" in text
    assert "Bring your ID" in text


def test_ics_description_has_no_internal_fields(w, api, mail_outbox):
    post(api(w.rec), url(w.short), schedule_body())
    event = mail_outbox.for_type("interview_invitation")[0].ics
    assert_no_internal_fields(event)
    text = ics_of(mail_outbox.for_type("interview_invitation")[0]).lower()
    for staff in (w.hr.email, w.rec.email, w.hm.email, w.panel_user.email):
        assert staff.lower() not in text
    assert "panel" not in text


def test_virtual_interview_carries_the_link_not_a_venue(w, api, mail_outbox):
    resp = post(
        api(w.rec),
        url(w.short),
        schedule_body(mode="virtual", venue="", meetingUrl="https://meet.example.test/abc"),
    )
    assert resp.status_code == 201, resp.content
    row = resp.json()
    assert row["meetingUrl"] == "https://meet.example.test/abc" and row["venue"] == ""
    [message] = mail_outbox.for_type("interview_invitation")
    assert "https://meet.example.test/abc" in message.body_html
    assert "LOCATION:https://meet.example.test/abc" in ics_of(message)


@pytest.mark.parametrize(
    ("over", "field"),
    [
        ({"venue": ""}, "venue"),
        ({"mode": "virtual", "venue": "", "meetingUrl": ""}, "meetingUrl"),
        (
            {"mode": "virtual", "venue": "", "meetingUrl": "http://meet.example.test/x"},
            "meetingUrl",
        ),
        ({"mode": "virtual", "venue": "", "meetingUrl": "javascript:alert(1)"}, "meetingUrl"),
        ({"roundNo": 9}, "roundNo"),
        ({"startsAt": "2020-01-01T10:00:00Z"}, "startsAt"),
        ({"durationMinutes": 2}, "durationMinutes"),
    ],
)
def test_bad_input_is_a_validation_error_and_nothing_is_created(w, api, mail_outbox, over, field):
    resp = post(api(w.rec), url(w.short), schedule_body(**over))
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert field in body["fieldErrors"]
    assert not Interview.objects.filter(application=w.short).exists()
    assert len(mail_outbox) == 0
    w.short.refresh_from_db()
    assert w.short.stage == "shortlisted"


def test_cc_must_be_a_company_address_and_everything_rolls_back(w, api, mail_outbox):
    resp = post(api(w.rec), url(w.short), schedule_body(cc=["boss@gmail.com"]))
    assert_problem(resp, 400, "CC_DOMAIN_NOT_ALLOWED")
    w.short.refresh_from_db()
    assert w.short.stage == "shortlisted" and not Interview.objects.filter(application=w.short)
    assert len(mail_outbox) == 0


def test_cc_company_address_is_copied(w, api, mail_outbox):
    post(api(w.rec), url(w.short), schedule_body(cc=["manager@vdtc.co.in"], bcc=["x@vdtc.co.in"]))
    [message] = mail_outbox.for_type("interview_invitation")
    assert message.cc == ["manager@vdtc.co.in"] and message.bcc == ["x@vdtc.co.in"]


def test_sender_must_belong_to_the_company(w, api, other_company):
    from apps.companies.models import SenderAddress

    foreign = SenderAddress.objects.create(
        company=other_company, from_name="X", from_email="x@vite.co.in"
    )
    resp = post(api(w.rec), url(w.short), schedule_body(senderId=str(foreign.pk)))
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_runs_twice_same_key_replays_and_a_new_key_conflicts(w, api, mail_outbox):
    client = api(w.rec)
    first = post(client, url(w.short), schedule_body(), HTTP_IDEMPOTENCY_KEY="u21-key-0001")
    again = post(client, url(w.short), schedule_body(), HTTP_IDEMPOTENCY_KEY="u21-key-0001")
    assert first.status_code == 201 and again.status_code == 201
    assert first.json() == again.json()
    assert Interview.objects.filter(application=w.short).count() == 1
    assert len(mail_outbox.for_type("interview_invitation")) == 1
    other = post(client, url(w.short), schedule_body())
    assert_problem(other, 409, "CONFLICT")
    assert Interview.objects.filter(application=w.short).count() == 1
    assert len(mail_outbox.for_type("interview_invitation")) == 1


def test_a_cancelled_round_can_be_scheduled_again(w, api):
    client = api(w.rec)
    first = post(client, url(w.short), schedule_body()).json()
    post(client, f"interviews/{first['id']}/cancel", {"reason": "Panel unavailable"})
    second = post(client, url(w.short), schedule_body())
    assert second.status_code == 201, second.content
    assert Interview.objects.filter(application=w.short, round_no=1).count() == 2
    assert Interview.objects.filter(application=w.short).exclude(state="cancelled").count() == 1


def test_second_round_needs_no_stage_move(w, api):
    client = api(w.rec)
    post(client, url(w.short), schedule_body())
    resp = post(client, url(w.short), schedule_body(roundNo=2, startsAt=iso(soon(7))))
    assert resp.status_code == 201, resp.content
    assert StageMove.objects.filter(application=w.short, to_stage="interview").count() == 1


def test_custom_sub_stage_can_schedule(w, api):
    stage = PipelineStageFactory(company=w.company)
    application = ApplicationFactory(job_post=w.job, stage=f"custom:{stage.pk}")
    resp = post(api(w.rec), url(application), schedule_body())
    assert resp.status_code == 201, resp.content
    application.refresh_from_db()
    assert application.stage == "interview"


@pytest.mark.parametrize("stage", ["applied", "screening", "documents", "offer"])
def test_scheduling_from_other_open_stages_is_refused(w, api, stage):
    application = ApplicationFactory(job_post=w.job, stage=stage)
    resp = post(api(w.rec), url(application), schedule_body())
    assert_problem(resp, 409, "STAGE_TRANSITION_NOT_ALLOWED")
    application.refresh_from_db()
    assert application.stage == stage and not Interview.objects.filter(application=application)


@pytest.mark.parametrize("stage", ["rejected", "withdrawn", "hired", "offer_declined"])
def test_scheduling_a_closed_application_is_refused(w, api, stage):
    application = ApplicationFactory(
        job_post=w.job,
        stage=stage,
        **({"stage_before_rejection": "shortlisted"} if stage == "rejected" else {}),
    )
    resp = post(api(w.rec), url(application), schedule_body())
    assert_problem(resp, 409, "STAGE_TRANSITION_NOT_ALLOWED")


def test_postponed_round_must_be_rescheduled_not_scheduled_again(w, api):
    client = api(w.rec)
    first = post(client, url(w.short), schedule_body()).json()
    post(client, f"interviews/{first['id']}/postpone", {"reason": "Panel unavailable"})
    resp = post(client, url(w.short), schedule_body())
    assert_problem(resp, 409, "CONFLICT")


def test_invitation_repeat_send_warning_sees_the_send(w, api):
    client = api(w.rec)
    post(client, url(w.short), schedule_body())
    resp = client.post(
        f"{BASE}/messages/summary",
        {"applicationIds": [str(w.short.pk)], "emailType": "interview_invitation"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["sentWithin24h"] == [str(w.short.pk)]


def test_schedule_permissions(w, api, outsider):
    assert_permission_matrix(
        f"{BASE}/{url(w.short)}",
        "post",
        allowed=[w.hr, w.rec],
        denied=[w.hm, w.panel_user, w.nobody],
        data_factory=lambda user: schedule_body(roundNo=9),  # allowed users stop at validation
    )
    assert_other_company_denied(api(outsider), "post", f"{BASE}/{url(w.short)}", schedule_body())


def test_another_companys_application_is_404(w, api, other_company):
    foreign = ApplicationFactory(
        job_post=JobPostFactory(company=other_company, state="published"), stage="shortlisted"
    )
    resp = post(api(w.hr), url(foreign), schedule_body())
    assert_problem(resp, 404, "NOT_FOUND")


# --- bulk ---------------------------------------------------------------------------------


def candidates(w, n=5, stage="shortlisted"):
    return [ApplicationFactory(job_post=w.job, stage=stage) for _ in range(n)]


def bulk_body(w, apps, **over) -> dict:
    day = (soon(6).astimezone(dt.UTC) + dt.timedelta(hours=6)).date()
    body = {
        "ids": [str(a.pk) for a in apps],
        "roundNo": 1,
        "date": day.isoformat(),
        "mode": "in_person",
        "venue": "Head office",
        "firstSlot": "12:15",
        "gapMinutes": 15,
        "breakStart": "13:00",
        "breakEnd": "14:00",
        "senderId": str(w.sender.pk),
    }
    body.update(over)
    return body


def ist_times(apps):
    from core.formatting import IST

    rows = Interview.objects.filter(application__in=apps).order_by("starts_at")
    return [r.starts_at.astimezone(IST).strftime("%H:%M") for r in rows]


def test_bulk_preview_computes_slots_in_selection_order_and_skips_the_break(w, api):
    apps = candidates(w, 5)
    resp = post(api(w.rec), "interviews/bulk-schedule/preview", bulk_body(w, apps))
    assert resp.status_code == 200, resp.content
    rows = resp.json()["slots"]
    assert [r["applicationId"] for r in rows] == [str(a.pk) for a in apps]
    from core.formatting import IST

    got = [
        dt.datetime.fromisoformat(r["startsAt"].replace("Z", "+00:00"))
        .astimezone(IST)
        .strftime("%H:%M")
        for r in rows
    ]
    assert got == ["12:15", "12:30", "12:45", "14:00", "14:15"]
    assert all(r["eligible"] for r in rows)
    assert Interview.objects.filter(application__in=apps).count() == 0  # nothing written


def test_bulk_preview_lists_ineligible_rows_without_a_slot(w, api):
    good = candidates(w, 2)
    bad = ApplicationFactory(job_post=w.job, stage="screening")
    resp = post(
        api(w.rec), "interviews/bulk-schedule/preview", bulk_body(w, [good[0], bad, good[1]])
    )
    rows = resp.json()["slots"]
    assert [r["eligible"] for r in rows] == [True, False, True]
    assert rows[1]["startsAt"] is None and rows[1]["reason"]
    assert rows[2]["startsAt"] != rows[0]["startsAt"]


def test_bulk_schedule_creates_one_batch_and_one_invitation_each(w, api, mail_outbox):
    apps = candidates(w, 5)
    resp = post(api(w.rec), "interviews/bulk-schedule", bulk_body(w, apps))
    assert resp.status_code == 200, resp.content
    result = resp.json()
    assert result["succeeded"] == 5 and result["failed"] == 0 and result["batchId"]
    assert ist_times(apps) == ["12:15", "12:30", "12:45", "14:00", "14:15"]
    batch = InterviewBatch.objects.get(pk=result["batchId"])
    assert batch.job_post_id == w.job.pk and batch.venue == "Head office"
    assert Interview.objects.filter(batch=batch).count() == 5
    assert InterviewBatch.objects.filter(job_post=w.job).count() == 1
    assert Interview.objects.filter(application__in=apps)[0].duration_minutes == 15
    assert len(mail_outbox.for_type("interview_invitation")) == 5
    for a in apps:
        a.refresh_from_db()
        assert a.stage == "interview"
    assert Event.objects.filter(event_type="interviews.interview.bulk_scheduled").count() == 1


def test_bulk_schedule_uses_edited_slots_verbatim(w, api):
    apps = candidates(w, 2)
    day = bulk_body(w, apps)["date"]
    edited = [
        {"applicationId": str(apps[0].pk), "startsAt": f"{day}T08:00:00Z"},  # 13:30 IST
        {"applicationId": str(apps[1].pk), "startsAt": f"{day}T05:00:00Z"},  # 10:30 IST
    ]
    resp = post(api(w.rec), "interviews/bulk-schedule", bulk_body(w, apps, slots=edited))
    assert resp.json()["succeeded"] == 2, resp.content
    assert Interview.objects.get(application=apps[0]).starts_at.hour == 8
    assert Interview.objects.get(application=apps[1]).starts_at.hour == 5


def test_bulk_twice_second_run_fails_every_row_with_conflict(w, api, mail_outbox):
    apps = candidates(w, 3)
    client = api(w.rec)
    first = post(client, "interviews/bulk-schedule", bulk_body(w, apps)).json()
    assert first["succeeded"] == 3
    second = post(client, "interviews/bulk-schedule", bulk_body(w, apps)).json()
    assert second["succeeded"] == 0 and second["failed"] == 3
    assert {r["code"] for r in second["results"]} == {"CONFLICT"}
    assert second["batchId"] is None  # no empty interview day left behind
    assert InterviewBatch.objects.filter(job_post=w.job).count() == 1
    assert Interview.objects.filter(application__in=apps).count() == 3
    assert len(mail_outbox.for_type("interview_invitation")) == 3


def test_bulk_reports_per_row_eligibility_and_continues(w, api):
    good = candidates(w, 2)
    bad = ApplicationFactory(job_post=w.job, stage="applied")
    resp = post(api(w.rec), "interviews/bulk-schedule", bulk_body(w, [good[0], bad, good[1]]))
    result = resp.json()
    assert result["succeeded"] == 2 and result["failed"] == 1
    failed = next(r for r in result["results"] if not r["ok"])
    assert failed["id"] == str(bad.pk) and failed["code"] == "STAGE_TRANSITION_NOT_ALLOWED"
    # the two good rows are not pushed back by the bad one
    assert ist_times(good) == ["12:15", "12:30"]


def test_bulk_ids_of_another_company_are_not_found_per_row(w, api, other_company):
    foreign = ApplicationFactory(
        job_post=JobPostFactory(company=other_company, state="published"), stage="shortlisted"
    )
    mine = candidates(w, 1)
    result = post(api(w.rec), "interviews/bulk-schedule", bulk_body(w, [*mine, foreign])).json()
    assert result["succeeded"] == 1
    row = next(r for r in result["results"] if r["id"] == str(foreign.pk))
    assert row["code"] == "NOT_FOUND"
    assert not Interview.objects.filter(application=foreign)


def test_bulk_needs_one_job(w, api):
    other_job = JobPostFactory(company=w.company, state="published")
    apps = [*candidates(w, 1), ApplicationFactory(job_post=other_job, stage="shortlisted")]
    resp = post(api(w.rec), "interviews/bulk-schedule", bulk_body(w, apps))
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert Interview.objects.filter(application__in=apps).count() == 0


def test_bulk_by_filter(w, api):
    apps = candidates(w, 2)
    body = bulk_body(w, apps)
    del body["ids"]
    body["filter"] = {"job": str(w.job.pk), "stage": "shortlisted"}
    resp = post(api(w.rec), "interviews/bulk-schedule", body)
    assert resp.status_code == 200, resp.content
    assert resp.json()["succeeded"] == 3  # the two plus ``w.short`` on the same job


def test_bulk_permissions(w, api, outsider):
    apps = candidates(w, 1)
    for path in ("interviews/bulk-schedule", "interviews/bulk-schedule/preview"):
        assert_permission_matrix(
            f"{BASE}/{path}",
            "post",
            allowed=[w.hr, w.rec],
            denied=[w.hm, w.panel_user, w.nobody],
            data_factory=lambda user: bulk_body(w, apps, roundNo=9),
        )
        assert_other_company_denied(api(outsider), "post", f"{BASE}/{path}", bulk_body(w, apps))
