"""The negotiated salary: forwarded by the panel, read only by the HR admin (U25 C4, H14)."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from django.db import connection

from apps.applications.factories import ApplicationFactory
from apps.interviews.factories import InterviewDecisionFactory, InterviewFactory
from apps.interviews.models import NegotiatedSalary
from apps.interviews.tests.conftest import BASE, soon
from apps.notifications.models import Notification
from core.models import Event, OutboundMessage
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

AMOUNT = 7391846  # an unmistakable figure: scanned for in every response
FORMATTED = "73,91,846"
NOTE = "Includes the travel allowance zq81"


@pytest.fixture
def iv(w):
    """A round-1 interview whose Qualified decision was recorded by ``panel_user``."""
    app = ApplicationFactory(job_post=w.job, stage="interview")
    interview = InterviewFactory(application=app, starts_at=soon(5))
    InterviewDecisionFactory(
        interview=interview,
        decision="qualified",
        decided_by=w.panel_user,
        panel_present=[w.panel_user],
    )
    return interview


def body(**over) -> dict:
    data = {"amount": AMOUNT, "basis": "per_annum", "note": NOTE}
    data.update(over)
    return data


def forward(client, interview, data, **extra):
    return client.post(
        f"{BASE}/interviews/{interview.pk}/negotiated-salary", data, format="json", **extra
    )


def read(client, interview):
    return client.get(f"{BASE}/applications/{interview.application_id}/negotiated-salary")


# --- forwarding -------------------------------------------------------------------------------


def test_panel_member_forwards_and_gets_only_when_and_by_whom(w, api, iv):
    resp = forward(api(w.panel_user), iv, body())
    assert resp.status_code == 201, resp.content
    assert set(resp.json()) == {"forwardedAt", "forwardedBy"}
    assert resp.json()["forwardedBy"] == w.panel_user.full_name
    assert str(AMOUNT) not in resp.content.decode() and "zq81" not in resp.content.decode()
    row = NegotiatedSalary.objects.get()
    assert row.amount_enc == str(AMOUNT) and row.note_enc == NOTE and row.basis == "per_annum"
    assert row.forwarded_by == w.panel_user and row.supersedes is None
    assert_event("interviews.salary.forwarded", subject=row)


def test_the_amount_and_note_are_stored_encrypted(w, api, iv):
    forward(api(w.panel_user), iv, body())
    with connection.cursor() as cursor:
        cursor.execute("SELECT amount_enc, note_enc FROM interviews_negotiatedsalary")
        amount_raw, note_raw = cursor.fetchone()
    assert str(AMOUNT).encode() not in bytes(amount_raw) and b"zq81" not in bytes(note_raw)


def test_hr_admin_gets_a_notification_without_the_amount(w, api, iv):
    forward(api(w.panel_user), iv, body())
    mine = Notification.objects.filter(type="salary.forwarded")
    assert set(mine.values_list("user_id", flat=True)) >= {w.hr.pk}
    assert not mine.filter(user__in=[w.rec, w.hm, w.panel_user, w.other_panelist]).exists()
    for n in mine:
        assert str(AMOUNT) not in f"{n.title} {n.body} {n.link}" and "zq81" not in n.body


@pytest.mark.parametrize("basis", ["per_month", "per_annum", "ctc_per_annum"])
def test_every_basis_is_accepted(w, api, iv, basis):
    assert forward(api(w.panel_user), iv, body(basis=basis)).status_code == 201


@pytest.mark.parametrize("amount", [None, 0, -5, 1.5, "abc", True, 10**12, [1], {"a": 1}])
def test_the_amount_must_be_a_positive_whole_number_of_rupees(w, api, iv, amount):
    resp = forward(api(w.panel_user), iv, body(amount=amount))
    assert resp.status_code == 400, (amount, resp.content)
    assert resp.json()["code"] == "VALIDATION_ERROR"
    assert not NegotiatedSalary.objects.exists()


def test_the_basis_is_required_and_must_be_known(w, api, iv):
    for basis in (None, "", "weekly"):
        resp = forward(api(w.panel_user), iv, body(basis=basis))
        assert_problem(resp, 400, "VALIDATION_ERROR")
        assert "basis" in resp.json()["fieldErrors"]


def test_a_digit_string_with_commas_is_accepted(w, api, iv):
    assert forward(api(w.panel_user), iv, body(amount="73,91,846")).status_code == 201
    assert NegotiatedSalary.objects.get().amount_enc == str(AMOUNT)


# --- only after a Qualified decision of that panel member -------------------------------------


@pytest.mark.parametrize("decision", ["not_qualified", "on_hold"])
def test_only_a_qualified_decision_allows_it(w, api, decision):
    app = ApplicationFactory(job_post=w.job, stage="interview")
    other = InterviewFactory(application=app, starts_at=soon(5))
    InterviewDecisionFactory(
        interview=other, decision=decision, decided_by=w.panel_user, panel_present=[w.panel_user]
    )
    assert_problem(forward(api(w.panel_user), other, body()), 409, "STATE_NOT_ALLOWED")
    assert not NegotiatedSalary.objects.exists()


def test_no_decision_yet_is_refused(w, api):
    app = ApplicationFactory(job_post=w.job, stage="interview")
    fresh = InterviewFactory(application=app, starts_at=soon(5))
    assert_problem(forward(api(w.panel_user), fresh, body()), 409, "STATE_NOT_ALLOWED")


def test_a_panel_member_who_was_not_present_cannot_forward(w, api, iv):
    assert_problem(forward(api(w.other_panelist), iv, body()), 409, "STATE_NOT_ALLOWED")


def test_a_present_panel_member_who_did_not_record_it_can_forward(w, api):
    app = ApplicationFactory(job_post=w.job, stage="interview")
    shared = InterviewFactory(application=app, starts_at=soon(5))
    InterviewDecisionFactory(
        interview=shared,
        decision="qualified",
        decided_by=w.panel_user,
        panel_present=[w.panel_user, w.other_panelist],
    )
    assert forward(api(w.other_panelist), shared, body()).status_code == 201


def test_a_changed_decision_that_is_no_longer_qualified_blocks_it(w, api, iv):
    first = iv.decisions.get()
    InterviewDecisionFactory(
        interview=iv,
        decision="not_qualified",
        decided_by=w.panel_user,
        panel_present=[w.panel_user],
        supersedes=first,
        change_reason="Reconsidered",
    )
    assert_problem(forward(api(w.panel_user), iv, body()), 409, "STATE_NOT_ALLOWED")


def test_a_closed_application_takes_no_salary(w, api):
    app = ApplicationFactory(job_post=w.job, stage="withdrawn")
    closed = InterviewFactory(application=app, starts_at=soon(5))
    InterviewDecisionFactory(
        interview=closed, decided_by=w.panel_user, panel_present=[w.panel_user]
    )
    assert_problem(forward(api(w.panel_user), closed, body()), 409, "STATE_NOT_ALLOWED")


# --- runs twice, corrections ------------------------------------------------------------------


def test_same_key_replays_and_a_second_identical_forward_is_409(w, api, iv):
    client = api(w.panel_user)
    first = forward(client, iv, body(), HTTP_IDEMPOTENCY_KEY="u25-salary-key")
    again = forward(client, iv, body(), HTTP_IDEMPOTENCY_KEY="u25-salary-key")
    assert first.status_code == again.status_code == 201
    assert again["Idempotent-Replay"] == "true"
    # no hint that the figure matched: the reason is asked for first
    assert_problem(forward(client, iv, body()), 400, "VALIDATION_ERROR")
    assert_problem(forward(client, iv, body(correctionReason="Again")), 409, "CONFLICT")
    assert NegotiatedSalary.objects.count() == 1
    assert_event("interviews.salary.forwarded", count=1)


def test_a_correction_needs_a_reason_and_appends_the_latest_counts(w, api, iv):
    client = api(w.panel_user)
    forward(client, iv, body())
    no_reason = forward(client, iv, body(amount=AMOUNT + 50000))
    assert_problem(no_reason, 400, "VALIDATION_ERROR")
    assert "correctionReason" in no_reason.json()["fieldErrors"]
    fixed = forward(client, iv, body(amount=AMOUNT + 50000, correctionReason="Typo in the figure"))
    assert fixed.status_code == 201, fixed.content
    assert NegotiatedSalary.objects.count() == 2
    entries = read(api(w.hr), iv).json()["entries"]
    assert [e["amount"] for e in entries] == [AMOUNT + 50000, AMOUNT]
    assert [e["isLatest"] for e in entries] == [True, False]
    assert entries[0]["correctionReason"] == "Typo in the figure"


# --- permissions ------------------------------------------------------------------------------


def test_forward_permissions(w, iv, api, outsider):
    url = f"{BASE}/interviews/{iv.pk}/negotiated-salary"
    assert_permission_matrix(
        url,
        "post",
        allowed=[w.panel_user, w.other_panelist],
        denied=[w.hr, w.rec, w.hm, w.nobody],
        data_factory=lambda user: body(),
    )
    assert_other_company_denied(api(outsider), "post", url, body())


def test_a_panel_member_of_another_job_gets_404(w, api, iv):
    from apps.requisitions.factories import member

    stranger = member(w.company, ["panel_member"])
    w.j2.panel.add(stranger)
    assert_problem(forward(api(stranger), iv, body()), 404, "NOT_FOUND")


def test_read_permissions(w, iv, api, outsider, tech_admin):
    forward(api(w.panel_user), iv, body())
    url = f"{BASE}/applications/{iv.application_id}/negotiated-salary"
    assert_permission_matrix(
        url,
        "get",
        allowed=[w.hr],
        denied=[w.rec, w.hm, w.panel_user, w.other_panelist, w.nobody],
    )
    assert_other_company_denied(api(outsider), "get", url)


def test_recruiter_hm_and_panel_get_403_with_no_amount_in_the_body(w, api, iv):
    forward(api(w.panel_user), iv, body())
    for user in (w.rec, w.hm, w.panel_user, w.other_panelist):
        resp = read(api(user), iv)
        assert_problem(resp, 403, "FORBIDDEN")
        assert str(AMOUNT) not in resp.content.decode()


def test_hr_admin_reads_the_figure_and_every_read_is_logged(w, api, iv):
    forward(api(w.panel_user), iv, body())
    client = api(w.hr)
    first = read(client, iv)
    assert first.status_code == 200, first.content
    assert first["Cache-Control"] == "private, no-store"
    [entry] = first.json()["entries"]
    assert entry["amount"] == AMOUNT and entry["basis"] == "per_annum" and entry["note"] == NOTE
    assert entry["forwardedBy"] == w.panel_user.full_name and entry["isLatest"] is True
    assert_event("salary.viewed", count=1)
    read(client, iv)
    read(client, iv)
    assert_event("salary.viewed", count=3)


def test_a_read_with_nothing_forwarded_is_still_logged(w, api, iv):
    resp = read(api(w.hr), iv)
    assert resp.status_code == 200 and resp.json()["entries"] == []
    assert_event("salary.viewed", count=1)


def test_the_technical_admin_can_read(w, api, iv, tech_admin):
    forward(api(w.panel_user), iv, body())
    assert read(api(tech_admin), iv).json()["entries"][0]["amount"] == AMOUNT


def test_the_salary_view_event_carries_no_figure(w, api, iv):
    forward(api(w.panel_user), iv, body())
    read(api(w.hr), iv)
    for event in Event.objects.filter(
        event_type__in=["salary.viewed", "interviews.salary.forwarded"]
    ):
        text = str(event.payload)
        assert str(AMOUNT) not in text and "zq81" not in text


# --- secrecy sweep ----------------------------------------------------------------------------


def test_the_figure_is_in_no_other_response_event_message_or_notification(w, api, iv):
    forward(api(w.panel_user), iv, body())
    forward(api(w.panel_user), iv, body(amount=AMOUNT + 1, correctionReason="Rounded"))
    app_id = iv.application_id
    secrets = [str(AMOUNT), str(AMOUNT + 1), FORMATTED, "zq81"]
    urls = [
        f"applications/{app_id}",
        f"applications/{app_id}/answers",
        f"applications/{app_id}/packet",
        f"interviews/{iv.pk}/packet",
        f"history/application/{app_id}",
        f"history/interviews.interview/{iv.pk}",
        "applications",
        "applications/export?format=csv",
        "interviews",
        f"interviews?applicationId={app_id}",
    ]
    if iv.batch_id:
        urls.append(f"interview-batches/{iv.batch_id}")
    for user in (w.hr, w.rec, w.hm, w.panel_user):
        client = api(user)
        for url in urls:
            resp = client.get(f"{BASE}/{url}")
            text = resp.content.decode(errors="ignore")
            for secret in secrets:
                assert secret not in text, f"{secret} leaked at {url} for {user.email}"
    # the decision response and the forward response
    assert str(AMOUNT) not in str(
        api(w.panel_user).get(f"{BASE}/applications/{app_id}/packet").json()
    )
    for event in Event.objects.all():
        if event.event_type == "salary.viewed":
            continue
        for secret in secrets:
            assert secret not in str(event.payload), event.event_type
    for message in OutboundMessage.objects.all():
        blob = f"{message.subject} {message.body_html} {message.body_text}"
        for secret in secrets:
            assert secret not in blob
    for note in Notification.objects.all():
        for secret in secrets:
            assert secret not in f"{note.title} {note.body}"


def test_the_packet_says_forwarded_on_by_for_everyone_but_no_figure(w, api, iv):
    forward(api(w.panel_user), iv, body())
    for user in (w.hr, w.rec, w.hm, w.panel_user):
        data = api(user).get(f"{BASE}/applications/{iv.application_id}/packet").json()
        assert data["salaryForwarded"]["forwardedBy"] == w.panel_user.full_name
        assert data["salaryForwarded"]["forwardedAt"]
        assert set(data["salaryForwarded"]) == {"forwardedAt", "forwardedBy"}


def test_can_forward_flag_in_the_packet(w, api, iv):
    assert api(w.panel_user).get(f"{BASE}/interviews/{iv.pk}/packet").json()["canForwardSalary"]
    assert (
        not api(w.other_panelist)
        .get(f"{BASE}/interviews/{iv.pk}/packet")
        .json()["canForwardSalary"]
    )
    assert not api(w.hr).get(f"{BASE}/interviews/{iv.pk}/packet").json()["canForwardSalary"]


def test_the_decision_form_flow_sends_salary_after_a_qualified_decision(w, api):
    app = ApplicationFactory(job_post=w.job, stage="interview")
    fresh = InterviewFactory(application=app, starts_at=soon(5), attendance="present")
    client = api(w.panel_user)
    saved = client.post(
        f"{BASE}/interviews/{fresh.pk}/decision",
        {"decision": "qualified", "score": 8, "panelPresentIds": [str(w.panel_user.pk)]},
        format="json",
    )
    assert saved.status_code == 201
    assert forward(client, fresh, body()).status_code == 201


# --- review fixes (C5) ------------------------------------------------------------------------


def test_a_forwarder_cannot_tell_a_right_guess_from_a_wrong_one(w, api, iv):
    """M1: with no reason, an identical and a different figure get the very same answer."""
    forward(api(w.panel_user), iv, body())
    shared = iv.decisions.get()
    shared.panel_present.add(w.other_panelist)
    guesser = api(w.other_panelist)
    right = forward(guesser, iv, body())
    wrong = forward(guesser, iv, body(amount=AMOUNT + 1))
    assert right.status_code == wrong.status_code == 400
    assert right.json()["fieldErrors"] == wrong.json()["fieldErrors"]
    # with a reason a different panel member's identical figure is just a correction (no 409)
    assert forward(guesser, iv, body(correctionReason="Checking")).status_code == 201
    assert NegotiatedSalary.objects.count() == 2


def test_identical_is_answered_only_to_the_one_who_forwarded_it(w, api, iv):
    client = api(w.panel_user)
    forward(client, iv, body())
    assert_problem(forward(client, iv, body(correctionReason="Same again")), 409, "CONFLICT")


def test_refused_attempts_leave_an_event_without_the_figure(w, api, iv):
    client = api(w.panel_user)
    forward(client, iv, body())
    forward(client, iv, body(amount=AMOUNT + 1))
    forward(client, iv, body(correctionReason="Same again"))
    refused = Event.objects.filter(event_type="interviews.salary.refused").order_by("occurred_at")
    assert [e.payload["reason"] for e in refused] == ["reason_required", "identical"]
    dump = " ".join(str(e.payload) for e in refused)
    assert str(AMOUNT) not in dump and str(AMOUNT + 1) not in dump and "zq81" not in dump


def test_forwarding_is_rate_limited_per_user(w, api, iv):
    url = f"{BASE}/interviews/{iv.pk}/negotiated-salary"
    with time_machine.travel(dt.datetime(2026, 12, 1, 10, 0, 5, tzinfo=dt.UTC), tick=False):
        client = api(w.panel_user)
        for i in range(10):
            resp = client.post(url, body(amount=AMOUNT + i, correctionReason="x"), format="json")
            assert resp.status_code in (201, 400, 409), resp.content
        assert_problem(client.post(url, body(), format="json"), 429, "RATE_LIMITED")


@pytest.mark.parametrize("state", ["cancelled", "postponed"])
def test_an_interview_that_is_not_scheduled_or_completed_takes_no_salary(w, api, iv, state):
    from apps.interviews.models import Interview

    InterviewFactory(application=iv.application, round_no=2, starts_at=soon(6))
    Interview.objects.filter(pk=iv.pk).update(state=state)
    assert_problem(forward(api(w.panel_user), iv, body()), 409, "STATE_NOT_ALLOWED")


def test_not_qualified_in_a_later_round_blocks_an_earlier_round_salary(w, api, iv):
    later = InterviewFactory(application=iv.application, round_no=2, starts_at=soon(6))
    InterviewDecisionFactory(
        interview=later,
        decision="not_qualified",
        decided_by=w.panel_user,
        panel_present=[w.panel_user],
    )
    assert_problem(forward(api(w.panel_user), iv, body()), 409, "STATE_NOT_ALLOWED")


def test_qualified_in_the_last_round_allows_it_even_after_an_earlier_not_qualified(w, api):
    app = ApplicationFactory(job_post=w.job, stage="interview")
    one = InterviewFactory(application=app, round_no=1, starts_at=soon(5))
    InterviewDecisionFactory(
        interview=one,
        decision="not_qualified",
        decided_by=w.panel_user,
        panel_present=[w.panel_user],
    )
    two = InterviewFactory(application=app, round_no=2, starts_at=soon(6))
    InterviewDecisionFactory(
        interview=two, decision="qualified", decided_by=w.panel_user, panel_present=[w.panel_user]
    )
    assert forward(api(w.panel_user), two, body()).status_code == 201
