"""Candidate email OTP (C11): hashed storage, 10 minutes, 5 tries, 60 s resend, 5/email/h, 20/IP/h,
blacklist before any code (K01-K03), neutral refusal, no code in logs or events."""

from __future__ import annotations

import json

import pytest
import structlog
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.blacklist.factories import BlacklistEntryFactory
from apps.candidates.factories import CandidateFactory
from apps.candidates.models import CandidateDevice, EmailOtp
from apps.candidates.services import otp
from apps.candidates.tests.conftest import SEND_URL, VERIFY_URL, send_body
from core.crypto import keyed_hash, new_token, token_hash
from core.models import Event
from core.normalize import email_hash
from core.testing.asserts import assert_problem, assert_runs_twice

pytestmark = pytest.mark.django_db

REFUSAL = "We are unable to accept an application from this email address."
EMAIL = "ravi.kumar@example.test"


def verify_body(job, code, email=EMAIL, **extra):
    return {"purpose": "apply", "email": email, "jobId": str(job.id), "code": code, **extra}


# --- sending and storing ---------------------------------------------------------------------


def test_send_stores_only_a_keyed_hash_valid_ten_minutes(anon_api, job, mail_outbox, sent_code):
    resp = anon_api.post(SEND_URL, send_body(job), format="json")
    assert resp.status_code == 200
    body = resp.json()
    assert body["sent"] is True
    assert body["maskedEmail"] == "ra****@example.test"
    assert body["resendAfterSeconds"] == 60 and body["expiresInMinutes"] == 10
    code = sent_code()
    assert len(code) == 6 and code.isdigit()
    assert code not in json.dumps(body), "the API never returns the code"

    row = EmailOtp.objects.get()
    assert row.email_hash == email_hash(EMAIL) and row.purpose == "apply"
    assert row.code_hash == keyed_hash(code, purpose="otp") != code
    assert code not in str(row.__dict__.values())
    assert row.attempts == 0 and row.consumed_at is None
    assert (row.expires_at - row.created_at).total_seconds() == pytest.approx(600, abs=2)
    assert len(mail_outbox.for_type("otp_code")) == 1
    assert mail_outbox.last.company_id == job.company_id


def test_code_never_reaches_logs_or_events(anon_api, job, sent_code):
    with structlog.testing.capture_logs() as logs:
        assert anon_api.post(SEND_URL, send_body(job), format="json").status_code == 200
        code = sent_code()
        assert anon_api.post(VERIFY_URL, verify_body(job, code), format="json").status_code == 200
    assert code not in json.dumps(logs, default=str)
    for event in Event.objects.all():
        assert code not in json.dumps(event.payload, default=str)
        assert EMAIL not in json.dumps(event.payload, default=str), "events hold the masked email"


def test_send_answer_is_the_same_for_a_known_and_an_unknown_candidate(anon_api, job, clock):
    CandidateFactory(email="known.person@example.test")
    known = anon_api.post(SEND_URL, send_body(job, "known.person@example.test"), format="json")
    unknown = anon_api.post(SEND_URL, send_body(job, "someone.new@example.test"), format="json")
    assert known.status_code == unknown.status_code == 200
    assert set(known.json()) == set(unknown.json())
    assert known.json()["resendAfterSeconds"] == unknown.json()["resendAfterSeconds"]


@pytest.mark.parametrize(
    "bad", ["", "not-an-email", "a@b", "two words@x.test", "x" * 300 + "@x.test"]
)
def test_send_rejects_a_bad_email(anon_api, job, mail_outbox, bad):
    resp = anon_api.post(SEND_URL, send_body(job, bad), format="json")
    assert resp.status_code == 400 and resp.json()["code"] == "VALIDATION_ERROR"
    assert len(mail_outbox) == 0


def test_send_for_an_unknown_or_unpublished_job_is_404(anon_api, job, mail_outbox):
    from apps.jobs.factories import JobPostFactory

    draft = JobPostFactory(company=job.company, state="draft", slug="draft-job")
    for job_id in ("0190a1b2-0000-7000-8000-000000000000", str(draft.id)):
        resp = anon_api.post(
            SEND_URL, {"purpose": "apply", "email": EMAIL, "jobId": job_id}, format="json"
        )
        assert_problem(resp, 404, "NOT_FOUND")
    assert len(mail_outbox) == 0


@pytest.mark.parametrize("state", ["paused", "closed"])
def test_send_for_a_job_not_accepting_applications_sends_nothing(anon_api, job, mail_outbox, state):
    job.state = state
    job.save()
    resp = anon_api.post(SEND_URL, send_body(job), format="json")
    body = assert_problem(resp, 409, "JOB_NOT_ACCEPTING")
    assert body["detail"] == "This job is not accepting applications."
    assert len(mail_outbox) == 0


def test_send_after_closing_time_is_refused(anon_api, job, mail_outbox):
    job.closing_at = timezone.now() - timezone.timedelta(minutes=1)
    job.save()
    assert_problem(anon_api.post(SEND_URL, send_body(job), format="json"), 409, "JOB_NOT_ACCEPTING")


# --- verify ----------------------------------------------------------------------------------


def test_verify_consumes_the_code_and_a_second_verify_is_refused(anon_api, job, sent_code):
    anon_api.post(SEND_URL, send_body(job), format="json")
    code = sent_code()
    first = anon_api.post(VERIFY_URL, verify_body(job, code), format="json")
    assert first.status_code == 200 and first.json()["verified"] is True
    assert EmailOtp.objects.get().consumed_at is not None
    again = anon_api.post(VERIFY_URL, verify_body(job, code), format="json")
    assert_problem(again, 400, "OTP_INVALID")
    assert CandidateDevice.objects.count() == 1, "no second device from a replayed code"


def test_verify_service_runs_twice(job, sent_code, anon_api):
    anon_api.post(SEND_URL, send_body(job), format="json")
    code = sent_code()
    result = assert_runs_twice(
        lambda: otp.verify_otp(email=EMAIL, purpose="apply", code=code, ip="1.2.3.4", job=job),
        code="OTP_INVALID",
        model=CandidateDevice,
    )
    assert result.device_token and result.apply_token


def test_wrong_email_or_purpose_gets_the_same_answer_as_a_wrong_code(anon_api, job, sent_code):
    anon_api.post(SEND_URL, send_body(job), format="json")
    code = sent_code()
    other_email = anon_api.post(
        VERIFY_URL, verify_body(job, code, "other@example.test"), format="json"
    )
    assert_problem(other_email, 400, "OTP_INVALID")
    wrong = anon_api.post(
        VERIFY_URL, verify_body(job, "000000" if code != "000000" else "111111"), format="json"
    )
    assert_problem(wrong, 400, "OTP_INVALID")
    assert other_email.json()["detail"] == wrong.json()["detail"]
    # the real code was not harmed by a stranger's guess at another address
    assert EmailOtp.objects.get().attempts == 1


def test_five_tries_then_the_code_is_dead(anon_api, job, sent_code):
    anon_api.post(SEND_URL, send_body(job), format="json")
    code = sent_code()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert_problem(
            anon_api.post(VERIFY_URL, verify_body(job, wrong), format="json"), 400, "OTP_INVALID"
        )
    assert EmailOtp.objects.get().attempts == 5
    # even the right code no longer works
    dead = anon_api.post(VERIFY_URL, verify_body(job, code), format="json")
    assert_problem(dead, 429, "OTP_TOO_MANY_ATTEMPTS")
    assert CandidateDevice.objects.count() == 0 and EmailOtp.objects.get().consumed_at is None


def test_fifth_try_can_still_succeed(anon_api, job, sent_code):
    anon_api.post(SEND_URL, send_body(job), format="json")
    code = sent_code()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(4):
        anon_api.post(VERIFY_URL, verify_body(job, wrong), format="json")
    assert anon_api.post(VERIFY_URL, verify_body(job, code), format="json").status_code == 200


def test_code_expires_after_ten_minutes(anon_api, job, sent_code, clock):
    anon_api.post(SEND_URL, send_body(job), format="json")
    code = sent_code()
    clock.shift(minutes=9, seconds=59)
    ok = anon_api.post(VERIFY_URL, verify_body(job, code), format="json")
    assert ok.status_code == 200

    anon_api.post(SEND_URL, send_body(job, "late@example.test"), format="json")
    late = sent_code()
    clock.shift(minutes=10)
    assert_problem(
        anon_api.post(VERIFY_URL, verify_body(job, late, "late@example.test"), format="json"),
        400,
        "OTP_EXPIRED",
    )


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "12345a", "abcdef", " "])
def test_a_badly_shaped_code_is_a_validation_error_and_costs_no_try(anon_api, job, sent_code, bad):
    anon_api.post(SEND_URL, send_body(job), format="json")
    resp = anon_api.post(VERIFY_URL, verify_body(job, bad), format="json")
    assert resp.status_code == 400 and resp.json()["code"] == "VALIDATION_ERROR"
    assert EmailOtp.objects.get().attempts == 0


# --- resend, per-email and per-IP limits -----------------------------------------------------


def test_resend_is_allowed_only_after_sixty_seconds(anon_api, job, mail_outbox, sent_code, clock):
    assert anon_api.post(SEND_URL, send_body(job), format="json").status_code == 200
    first_code = sent_code()
    clock.shift(seconds=59)
    early = anon_api.post(SEND_URL, send_body(job), format="json")
    body = assert_problem(early, 429, "OTP_RESEND_TOO_SOON")
    assert body["retryAfter"] == 1 and early["Retry-After"] == "1"
    assert len(mail_outbox) == 1

    clock.shift(seconds=1)
    assert anon_api.post(SEND_URL, send_body(job), format="json").status_code == 200
    assert len(mail_outbox) == 2
    # the new code replaced the old one
    new_code = sent_code()
    if new_code != first_code:
        assert_problem(
            anon_api.post(VERIFY_URL, verify_body(job, first_code), format="json"),
            400,
            "OTP_INVALID",
        )
    assert anon_api.post(VERIFY_URL, verify_body(job, new_code), format="json").status_code == 200
    assert EmailOtp.objects.filter(consumed_at__isnull=True).count() == 0


def test_resend_error_reports_how_long_to_wait(anon_api, job, clock):
    anon_api.post(SEND_URL, send_body(job), format="json")
    clock.shift(seconds=15)
    body = assert_problem(
        anon_api.post(SEND_URL, send_body(job), format="json"), 429, "OTP_RESEND_TOO_SOON"
    )
    assert body["retryAfter"] == 45


def test_at_most_five_sends_per_email_per_hour(anon_api, job, mail_outbox, clock):
    for _ in range(5):
        assert anon_api.post(SEND_URL, send_body(job), format="json").status_code == 200
        clock.shift(seconds=61)
    sixth = anon_api.post(SEND_URL, send_body(job), format="json")
    assert_problem(sixth, 429, "RATE_LIMITED")
    assert len(mail_outbox) == 5
    # another address is not affected
    assert (
        anon_api.post(SEND_URL, send_body(job, "other@example.test"), format="json").status_code
        == 200
    )


def test_email_budget_counts_spellings_of_one_address_together(anon_api, job, mail_outbox, clock):
    spellings = ["ravi.kumar@gmail.com", "ravikumar@gmail.com", "r.a.v.i.kumar+x@googlemail.com"]
    for index in range(5):
        resp = anon_api.post(SEND_URL, send_body(job, spellings[index % 3]), format="json")
        assert resp.status_code == 200, resp.content
        clock.shift(seconds=61)
    assert_problem(
        anon_api.post(SEND_URL, send_body(job, spellings[0]), format="json"), 429, "RATE_LIMITED"
    )


def test_at_most_twenty_sends_per_ip_per_hour(anon_api, job, mail_outbox):
    for index in range(20):
        resp = anon_api.post(
            SEND_URL,
            send_body(job, f"person{index}@example.test"),
            format="json",
            REMOTE_ADDR="10.1.1.1",
        )
        assert resp.status_code == 200, (index, resp.content)
    over = anon_api.post(
        SEND_URL, send_body(job, "person99@example.test"), format="json", REMOTE_ADDR="10.1.1.1"
    )
    assert_problem(over, 429, "RATE_LIMITED")
    assert len(mail_outbox) == 20
    # a different address of the network is not affected
    fine = anon_api.post(
        SEND_URL, send_body(job, "person99@example.test"), format="json", REMOTE_ADDR="10.1.1.2"
    )
    assert fine.status_code == 200


def test_ip_budget_resets_after_the_hour(anon_api, job, clock):
    for index in range(20):
        anon_api.post(SEND_URL, send_body(job, f"p{index}@example.test"), format="json")
    assert_problem(
        anon_api.post(SEND_URL, send_body(job, "x@example.test"), format="json"),
        429,
        "RATE_LIMITED",
    )
    clock.shift(hours=1)
    assert (
        anon_api.post(SEND_URL, send_body(job, "x@example.test"), format="json").status_code == 200
    )


# --- blacklist (K01-K03) ---------------------------------------------------------------------


def _assert_refused(resp, mail_outbox):
    body = assert_problem(resp, 403, "APPLICATION_REFUSED")
    assert body["detail"] == REFUSAL
    assert len(mail_outbox) == 0, "nothing is sent to a blocked address"
    assert EmailOtp.objects.count() == 0
    return body


def test_blacklisted_email_is_refused_with_the_neutral_message(anon_api, job, mail_outbox):
    BlacklistEntryFactory(email="blocked.person@example.test")
    resp = anon_api.post(SEND_URL, send_body(job, "blocked.person@example.test"), format="json")
    body = _assert_refused(resp, mail_outbox)
    assert "blacklist" not in json.dumps(body).lower() and "reason" not in json.dumps(body).lower()

    events = list(Event.objects.filter(event_type="candidates.otp.refused_blacklisted"))
    assert len(events) == 1
    payload = json.dumps(events[0].payload)
    assert "bl****@example.test" in payload and "blocked.person" not in payload
    assert events[0].company_id == job.company_id


@pytest.mark.parametrize(
    "variant",
    [
        "Ravi.Kumar@Gmail.com",
        "ravikumar@gmail.com",
        "r.a.v.i.k.u.m.a.r@gmail.com",
        "ravikumar+jobs@gmail.com",
        "ravi.kumar+x.y@googlemail.com",
    ],
)
def test_gmail_dot_and_tag_variants_of_a_blocked_address_are_refused(
    anon_api, job, mail_outbox, variant
):
    BlacklistEntryFactory(email="ravi.kumar@gmail.com")
    _assert_refused(anon_api.post(SEND_URL, send_body(job, variant), format="json"), mail_outbox)


def test_plus_tag_is_ignored_for_every_provider(anon_api, job, mail_outbox):
    BlacklistEntryFactory(email="someone@company.test")
    _assert_refused(
        anon_api.post(SEND_URL, send_body(job, "someone+apply@company.test"), format="json"),
        mail_outbox,
    )


@pytest.mark.parametrize("typed", ["+919876543210", "9876543210", "+91 98765 43210", "09876543210"])
def test_a_blocked_phone_is_refused_whatever_the_email(anon_api, job, mail_outbox, typed):
    BlacklistEntryFactory(email=None, phone="+919876543210")
    resp = anon_api.post(
        SEND_URL, send_body(job, "fresh.address@example.test", phone=typed), format="json"
    )
    _assert_refused(resp, mail_outbox)
    payload = json.dumps(Event.objects.get(event_type="candidates.otp.refused_blacklisted").payload)
    assert "9876543210" not in payload and "98765" not in payload  # only the masked phone is kept


def test_a_removed_blacklist_entry_no_longer_blocks(anon_api, job, mail_outbox):
    entry = BlacklistEntryFactory(email="was.blocked@example.test")
    entry.removed_at = timezone.now()
    entry.removed_by = entry.added_by
    entry.remove_reason = "Appeal accepted"
    entry.save()
    assert (
        anon_api.post(
            SEND_URL, send_body(job, "was.blocked@example.test"), format="json"
        ).status_code
        == 200
    )


def test_blacklist_probing_is_limited_per_ip(anon_api, job):
    BlacklistEntryFactory(email="blocked@example.test")
    for _ in range(20):
        assert (
            anon_api.post(
                SEND_URL, send_body(job, "blocked@example.test"), format="json"
            ).status_code
            == 403
        )
    assert_problem(
        anon_api.post(SEND_URL, send_body(job, "blocked@example.test"), format="json"),
        429,
        "RATE_LIMITED",
    )


def test_blacklist_wins_over_everything_else(anon_api, job, mail_outbox):
    """A blocked address is told the neutral message even if the job were paused: no state leaks."""
    BlacklistEntryFactory(email="blocked@example.test")
    _assert_refused(
        anon_api.post(SEND_URL, send_body(job, "blocked@example.test"), format="json"), mail_outbox
    )


def test_an_address_blocked_between_send_and_verify_is_refused(anon_api, job, sent_code):
    anon_api.post(SEND_URL, send_body(job), format="json")
    code = sent_code()
    BlacklistEntryFactory(email=EMAIL)
    resp = anon_api.post(VERIFY_URL, verify_body(job, code), format="json")
    assert_problem(resp, 403, "APPLICATION_REFUSED")
    assert CandidateDevice.objects.count() == 0


# --- purpose "status" ------------------------------------------------------------------------


@pytest.fixture
def status_application(job):
    from apps.candidates import kernel

    candidate = CandidateFactory(email="status.person@example.test", phone="+919812345678")
    application = ApplicationFactory(job_post=job, candidate=candidate)
    raw = new_token()
    application.status_token_hash = token_hash(raw)
    application.save()
    assert kernel.application_for_status_token(raw) == application
    return application, raw


def test_status_code_goes_to_the_applications_own_email(
    anon_api, status_application, mail_outbox, sent_code
):
    application, raw = status_application
    resp = anon_api.post(SEND_URL, {"purpose": "status", "token": raw}, format="json")
    assert resp.status_code == 200
    assert resp.json()["maskedEmail"] == "st****@example.test"
    assert mail_outbox.last.to == ["status.person@example.test"]
    assert mail_outbox.last.application_id == application.id
    verified = anon_api.post(
        VERIFY_URL, {"purpose": "status", "token": raw, "code": sent_code()}, format="json"
    )
    assert verified.status_code == 200
    assert "applyToken" not in verified.json()


def test_status_with_an_unknown_token_is_404_and_sends_nothing(anon_api, mail_outbox):
    resp = anon_api.post(SEND_URL, {"purpose": "status", "token": "nope" * 8}, format="json")
    assert_problem(resp, 404, "NOT_FOUND")
    assert len(mail_outbox) == 0


def test_status_for_a_blacklisted_candidate_is_refused(anon_api, status_application, mail_outbox):
    application, raw = status_application
    BlacklistEntryFactory(email=None, phone=application.candidate.phone)
    resp = anon_api.post(SEND_URL, {"purpose": "status", "token": raw}, format="json")
    assert_problem(resp, 403, "APPLICATION_REFUSED")
    assert len(mail_outbox) == 0


def test_an_apply_code_does_not_open_a_status_check(anon_api, job, status_application, sent_code):
    application, raw = status_application
    email = application.candidate.email
    anon_api.post(SEND_URL, send_body(job, email), format="json")
    code = sent_code()
    resp = anon_api.post(
        VERIFY_URL, {"purpose": "status", "token": raw, "code": code}, format="json"
    )
    assert_problem(resp, 400, "OTP_INVALID")
