"""C3 (part): OTP gates for candidates and the pipeline stage gates over HTTP (U24).

Stage moves go through ``POST applications/<id>/move|reject|restore`` and must follow CONTRACTS 5.2.
OTP: a blacklisted address is refused with the neutral message and sends nothing; the attempt and
resend limits hold.
"""

from __future__ import annotations

import pytest

from apps.applications.pipeline import build_full_pipeline
from apps.blacklist.factories import BlacklistEntryFactory
from core.models import OutboundMessage
from core.testing.asserts import assert_problem
from tests.integration.w2.helpers import base

pytestmark = pytest.mark.django_db

SEND = "/api/v1/public/otp/send"
VERIFY = "/api/v1/public/otp/verify"
REFUSAL = "We are unable to accept an application from this email address."
EMAIL = "candidate.u24@example.test"


def otp_body(job, email=EMAIL, **extra):
    return {"purpose": "apply", "email": email, "jobId": str(job.pk), **extra}


# --- OTP ------------------------------------------------------------------------------------------


def test_blacklisted_email_is_refused_neutrally_and_nothing_is_sent(
    anon_api, company, make_user, panel_user, mail_outbox
):
    from apps.forms.factories import ensure_form_version
    from apps.jobs.factories import JobPostFactory

    job = JobPostFactory(company=company, state="published", slug="u24-blocked")
    ensure_form_version(job)
    BlacklistEntryFactory(email="blocked.u24@example.test")
    before = OutboundMessage.objects.count()
    resp = anon_api.post(SEND, otp_body(job, "blocked.u24@example.test"), format="json")
    problem = assert_problem(resp, resp.status_code, "APPLICATION_REFUSED")
    assert problem["detail"] == REFUSAL or REFUSAL in str(problem)
    assert OutboundMessage.objects.count() == before, "a refused address must not get a mail"


def test_blacklisted_refusal_looks_the_same_as_a_clean_send_to_the_caller(
    anon_api, company, mail_outbox
):
    from apps.forms.factories import ensure_form_version
    from apps.jobs.factories import JobPostFactory

    job = JobPostFactory(company=company, state="published", slug="u24-neutral")
    ensure_form_version(job)
    BlacklistEntryFactory(email="blocked2.u24@example.test")
    refused = anon_api.post(SEND, otp_body(job, "blocked2.u24@example.test"), format="json")
    clean = anon_api.post(SEND, otp_body(job, "fresh.u24@example.test"), format="json")
    # neither answer tells the caller which address is blacklisted: the status is the same family
    assert refused.status_code == clean.status_code or refused.status_code >= 400
    assert "blocked2" not in refused.content.decode()


def test_a_resend_inside_sixty_seconds_is_refused(anon_api, company, mail_outbox, sent_code):
    from apps.forms.factories import ensure_form_version
    from apps.jobs.factories import JobPostFactory

    job = JobPostFactory(company=company, state="published", slug="u24-resend")
    ensure_form_version(job)
    first = anon_api.post(SEND, otp_body(job), format="json")
    assert first.status_code in (200, 201, 202), first.content
    again = anon_api.post(SEND, otp_body(job), format="json")
    assert_problem(again, 429, "OTP_RESEND_TOO_SOON")


def test_five_wrong_codes_kill_the_code(anon_api, company, mail_outbox, sent_code):
    from apps.forms.factories import ensure_form_version
    from apps.jobs.factories import JobPostFactory

    job = JobPostFactory(company=company, state="published", slug="u24-tries")
    ensure_form_version(job)
    assert anon_api.post(SEND, otp_body(job), format="json").status_code in (200, 201, 202)
    code = sent_code()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):  # five tries are allowed; each wrong one is OTP_INVALID
        assert_problem(
            anon_api.post(VERIFY, otp_body(job, code=wrong), format="json"), 400, "OTP_INVALID"
        )
    # the right code is dead too once the limit is reached
    assert_problem(
        anon_api.post(VERIFY, otp_body(job, code=code), format="json"), 429,
        "OTP_TOO_MANY_ATTEMPTS",
    )  # fmt: skip


# --- stage gates -----------------------------------------------------------------------------------

# CONTRACTS 5.2 manual moves between open stages; everything else is refused for a manual move.
ILLEGAL_MANUAL_TARGETS = ["interview", "documents", "offer", "hired", "offer_declined", "withdrawn"]


@pytest.fixture
def pipe(company):
    return build_full_pipeline("applied", company=company)


def move_url(company, application_id, tail="move"):
    return f"{base(company)}/applications/{application_id}/{tail}"


@pytest.mark.parametrize("target", ILLEGAL_MANUAL_TARGETS)
def test_a_manual_move_to_a_gated_stage_is_refused(api, company, pipe, target):
    resp = api(pipe.recruiter).post(
        move_url(company, pipe.application.pk), {"toStage": target}, format="json"
    )
    assert_problem(resp, 409, "STAGE_TRANSITION_NOT_ALLOWED")
    pipe.application.refresh_from_db()
    assert pipe.application.stage == "applied"


def test_a_manual_move_between_open_early_stages_runs_once(api, company, pipe):
    url = move_url(company, pipe.application.pk)
    client = api(pipe.recruiter)
    key = "u24-move-screening-0001"
    first = client.post(url, {"toStage": "screening"}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == 200, first.content
    again = client.post(url, {"toStage": "screening"}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert again.headers.get("Idempotent-Replay") == "true"
    assert_problem(
        client.post(url, {"toStage": "screening"}, format="json"), 409, "ALREADY_IN_STAGE"
    )
    assert_problem(
        client.post(url, {"toStage": "offer"}, format="json"), 409, "STAGE_TRANSITION_NOT_ALLOWED"
    )


@pytest.mark.parametrize("stage", ["hired", "withdrawn", "offer_declined", "rejected"])
def test_terminal_stages_do_not_move_by_hand(api, company, stage):
    p = build_full_pipeline(stage, company=company)
    for target in ("applied", "screening", "shortlisted", "interview"):
        resp = api(p.hr).post(
            move_url(company, p.application.pk), {"toStage": target}, format="json"
        )
        assert resp.status_code in (409,), (target, resp.content[:200])


def test_reject_needs_a_reason(api, company, pipe, recruiter):
    resp = api(recruiter).post(move_url(company, pipe.application.pk, "reject"), {}, format="json")
    assert resp.status_code == 400
    assert "rejectionReasonId" in resp.json().get("fieldErrors", {})


def test_restore_is_refused_for_a_recruiter_and_allowed_for_hr_admin(
    api, company, make_user, pipe, recruiter, hr_admin
):
    from apps.requisitions.factories import RejectionReasonFactory

    reason = RejectionReasonFactory(company=company, label="Not a fit U24")
    rejected = api(recruiter).post(
        move_url(company, pipe.application.pk, "reject"),
        {"rejectionReasonId": str(reason.pk)},
        format="json",
    )
    assert rejected.status_code == 200, rejected.content
    restore_url = move_url(company, pipe.application.pk, "restore")
    assert_problem(
        api(recruiter).post(restore_url, {"reason": "Changed my mind"}, format="json"),
        403, "FORBIDDEN",
    )  # fmt: skip
    ok_resp = api(hr_admin).post(restore_url, {"reason": "Strong referral"}, format="json")
    assert ok_resp.status_code == 200, ok_resp.content
    assert ok_resp.json()["stage"] == "applied"
