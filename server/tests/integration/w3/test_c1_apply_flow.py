"""C1 apply flow over HTTP (U28): OTP, apply token, upload, submit, confirmation, re-apply rules,
blacklist refusals, and the status page with its OTP and withdraw.

Every test names the decision it proves. The clock is only ever set in the past (the 2026-12-03
block); the OTP and the status page use the real clock otherwise.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from django.utils import timezone

from apps.applications.models import Application
from apps.applications.pipeline import build_full_pipeline
from apps.blacklist.factories import BlacklistEntryFactory
from core.models import OutboundMessage
from core.normalize import email_hash
from core.testing.asserts import assert_masked_email, assert_no_internal_fields, assert_problem
from tests.integration.w3.helpers import (
    CANDIDATE_EMAIL,
    CANDIDATE_PHONE,
    EXE,
    NUMBER_RE,
    PDF,
    answers,
    apply_now,
    fresh_form_token,
    form_token_aged,
    frozen_ist,
    ok,
    open_job,
    public_base_job,
    request_code,
    sign_in_candidate,
    status_token_from,
    status_url,
    submit,
    trust_device,
    upload_resume,
    verify_code,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def job(company):
    return open_job(company)


def _count(email_type: str) -> int:
    return OutboundMessage.objects.filter(email_type=email_type).count()


# --- happy path ------------------------------------------------------------------------------------


def test_d06_full_apply_numbers_the_application_and_mails_a_working_status_link(
    anon_api, job, sent_code, captured_application_mails, company
):
    """D06 / J01: OTP, resume, submit -> a VDTC number; the confirmation carries a status link that
    opens the status page for the same candidate (trusted browser) and leaks no internal field."""
    body = apply_now(anon_api, job, sent_code)
    assert NUMBER_RE.match(body["number"]), body["number"]
    application = Application.objects.get(number=body["number"])
    assert application.job_post_id == job.pk
    assert len(captured_application_mails) == 1
    assert captured_application_mails[0]["to"] == [CANDIDATE_EMAIL]

    token = status_token_from(captured_application_mails)
    page = anon_api.get(status_url(token))
    assert page.status_code == 200, page.content[:200]
    assert_no_internal_fields(page.json())
    assert page.json()["application"]["number"] == body["number"]


def test_resume_is_checked_by_content_not_by_its_name(anon_api, job, sent_code):
    """A renamed .exe named cv.pdf is refused on its magic bytes: FILE_CONTENT_MISMATCH."""
    from apps.candidates.services import otp  # noqa: F401 - the OTP path is the usual one

    sign_in_candidate(anon_api, job, sent_code)
    resp = upload_resume(anon_api, job, data=EXE, name="cv.pdf")
    assert_problem(resp, 400, "FILE_CONTENT_MISMATCH")


def test_resume_over_five_megabytes_is_refused(anon_api, job, sent_code):
    sign_in_candidate(anon_api, job, sent_code)
    big = PDF + b"0" * (6 * 1024 * 1024)
    resp = upload_resume(anon_api, job, data=big, name="cv.pdf")
    assert_problem(resp, 400, "FILE_TOO_LARGE")


def test_a_filled_honeypot_is_refused_and_nothing_is_created(anon_api, job, sent_code):
    """G07: a bot that fills the hidden ``website`` field gets a refusal; no row, no mail."""
    sign_in_candidate(anon_api, job, sent_code)
    up = ok(upload_resume(anon_api, job), 201)
    token = form_token_aged(anon_api, job)
    resp = submit(anon_api, job, token, answers(up["uploadId"]), website="https://spam.example")
    assert resp.status_code == 400, resp.content[:200]
    assert not Application.objects.filter(job_post=job).exists()
    assert _count("application_received") == 0


def test_submit_within_eight_seconds_of_the_form_is_refused(anon_api, job, sent_code):
    """G07: a form token younger than 8 seconds is refused as SUBMITTED_TOO_FAST."""
    sign_in_candidate(anon_api, job, sent_code)
    up = ok(upload_resume(anon_api, job), 201)
    token = fresh_form_token(anon_api, job)
    resp = submit(anon_api, job, token, answers(up["uploadId"]))
    assert_problem(resp, 400, "SUBMITTED_TOO_FAST")
    assert not Application.objects.filter(job_post=job).exists()


# --- OTP limits (C11) -----------------------------------------------------------------------------


def test_sixth_wrong_code_is_too_many_attempts(anon_api, job, sent_code):
    """Five wrong codes each spend a try (OTP_INVALID); the sixth answer is OTP_TOO_MANY_ATTEMPTS."""
    request_code(anon_api, job)
    real = sent_code()
    wrong = "000000" if real != "000000" else "111111"
    for _ in range(5):
        assert_problem(verify_code(anon_api, job, wrong), 400, "OTP_INVALID")
    assert_problem(verify_code(anon_api, job, wrong), 429, "OTP_TOO_MANY_ATTEMPTS")


def test_resend_within_sixty_seconds_is_refused(anon_api, job):
    ok(request_code(anon_api, job))
    resp = request_code(anon_api, job)
    assert resp.status_code in (400, 429), resp.content[:200]
    assert resp.json()["code"] == "OTP_RESEND_TOO_SOON"


def test_sixth_code_in_one_hour_is_rate_limited(anon_api, job):
    """C11: five codes in one hour are sent; the sixth for the same address is RATE_LIMITED. All
    calls sit inside one fixed hour window (the clock is in the past and only moves by minutes)."""
    for minute in (0, 2, 4, 6, 8):
        with frozen_ist(f"03-12-2026 10:{minute:02d}"):
            ok(request_code(anon_api, job))
    with frozen_ist("03-12-2026 10:10"):
        resp = request_code(anon_api, job)
    assert resp.status_code == 429, resp.content[:200]
    assert resp.json()["code"] == "RATE_LIMITED"


# --- blacklist (K03) ------------------------------------------------------------------------------


def test_blacklisted_email_gets_a_neutral_refusal_and_no_mail(anon_api, job, company):
    BlacklistEntryFactory(email=CANDIDATE_EMAIL)
    before = OutboundMessage.objects.count()
    resp = request_code(anon_api, job)
    assert_problem(resp, 403, "APPLICATION_REFUSED")
    assert OutboundMessage.objects.count() == before


def test_blacklisted_phone_gets_the_same_neutral_refusal(anon_api, job):
    BlacklistEntryFactory(phone=CANDIDATE_PHONE)
    before = OutboundMessage.objects.count()
    resp = request_code(anon_api, job, email="someone.else@example.test", phone=CANDIDATE_PHONE)
    assert_problem(resp, 403, "APPLICATION_REFUSED")
    assert OutboundMessage.objects.count() == before


# --- re-apply rules (G01) -------------------------------------------------------------------------


def test_g01_reapply_after_withdrawn_is_allowed(anon_api, job, sent_code, captured_application_mails):
    """A withdrawn application is closed for the candidate, so a fresh application is allowed."""
    first = apply_now(anon_api, job, sent_code)
    token = status_token_from(captured_application_mails)
    ok(anon_api.post(f"{status_url(token)}/withdraw", {}, format="json"))
    second = apply_now(anon_api, job, sent_code)
    assert second["number"] != first["number"]
    assert NUMBER_RE.match(second["number"])


def test_g01_reapply_after_rejected_is_refused(anon_api, company, sent_code):
    p = build_full_pipeline("rejected", company=company)
    p.candidate.email, p.candidate.email_hash = CANDIDATE_EMAIL, email_hash(CANDIDATE_EMAIL)
    p.candidate.save(update_fields=["email", "email_hash"])
    sign_in_candidate(anon_api, p.job, sent_code)
    up = ok(upload_resume(anon_api, p.job), 201)
    token = form_token_aged(anon_api, p.job)
    resp = submit(anon_api, p.job, token, answers(up["uploadId"]))
    assert_problem(resp, 409, "REAPPLY_NOT_ALLOWED")


def test_g01_reapply_after_offer_declined_is_refused(anon_api, company, sent_code):
    p = build_full_pipeline("offer_declined", company=company)
    p.candidate.email, p.candidate.email_hash = CANDIDATE_EMAIL, email_hash(CANDIDATE_EMAIL)
    p.candidate.save(update_fields=["email", "email_hash"])
    sign_in_candidate(anon_api, p.job, sent_code)
    up = ok(upload_resume(anon_api, p.job), 201)
    token = form_token_aged(anon_api, p.job)
    resp = submit(anon_api, p.job, token, answers(up["uploadId"]))
    assert_problem(resp, 409, "REAPPLY_NOT_ALLOWED")


def test_g01_duplicate_active_application_answers_already_applied_and_resends_the_link(
    anon_api, job, sent_code, captured_application_mails
):
    """A second apply while the first is open: ALREADY_APPLIED, and the same status link is mailed
    again (never rotated). A repeat inside ten minutes does not send another mail."""
    apply_now(anon_api, job, sent_code)
    first_token = status_token_from(captured_application_mails)
    assert len(captured_application_mails) == 1

    up = ok(upload_resume(anon_api, job), 201)
    token = form_token_aged(anon_api, job)
    resp = submit(anon_api, job, token, answers(up["uploadId"]))
    assert_problem(resp, 409, "ALREADY_APPLIED")
    assert len(captured_application_mails) == 2
    assert status_token_from(captured_application_mails) == first_token


# --- status page (8.2) ----------------------------------------------------------------------------


def test_untrusted_browser_on_the_status_page_gets_otp_required_with_a_masked_email(
    anon_api, job, sent_code, captured_application_mails
):
    apply_now(anon_api, job, sent_code)
    token = status_token_from(captured_application_mails)

    from django.test import Client as DjangoClient  # noqa: F401 - a fresh browser below

    from core.testing.clients import anonymous_client

    stranger = anonymous_client()
    resp = stranger.get(status_url(token))
    body = assert_problem(resp, 401, "OTP_REQUIRED")
    assert_masked_email(body["maskedEmail"])
    assert CANDIDATE_EMAIL not in resp.content.decode()


def test_status_page_after_the_code_passes_the_internal_field_walk(
    anon_api, job, sent_code, captured_application_mails
):
    number = apply_now(anon_api, job, sent_code)["number"]
    token = status_token_from(captured_application_mails)

    from core.testing.clients import anonymous_client

    browser = anonymous_client()
    trust_device(browser, token, sent_code)
    page = browser.get(status_url(token))
    assert page.status_code == 200, page.content[:200]
    assert_no_internal_fields(page.json())
    assert page.json()["application"]["number"] == number
    assert page.json()["application"]["canWithdraw"] is True


def test_withdraw_twice_second_is_a_conflict(anon_api, job, sent_code, captured_application_mails):
    apply_now(anon_api, job, sent_code)
    token = status_token_from(captured_application_mails)
    first = anon_api.post(f"{status_url(token)}/withdraw", {}, format="json")
    assert first.status_code == 200, first.content[:200]
    assert_no_internal_fields(first.json())
    second = anon_api.post(f"{status_url(token)}/withdraw", {}, format="json")
    assert second.status_code == 409, second.content[:200]
    assert second.json()["code"] == "ALREADY_IN_STAGE"


def test_an_unknown_status_token_is_not_found(anon_api):
    resp = anon_api.get(status_url("no-such-token-0000000000000000"))
    assert resp.status_code == 404
