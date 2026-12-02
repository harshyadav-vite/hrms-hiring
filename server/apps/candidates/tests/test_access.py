"""Trusted device (C10), apply token, form token and their refusal rules (CONTRACTS 6.5)."""

from __future__ import annotations

import datetime as dt

import jwt
import pytest
from django.test import override_settings
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory

from apps.applications.factories import ApplicationFactory
from apps.blacklist.factories import BlacklistEntryFactory
from apps.candidates import access
from apps.candidates.access import ProblemExtrasMixin
from apps.candidates.factories import CandidateFactory
from apps.candidates.models import CandidateDevice
from apps.candidates.tests.conftest import SEND_URL, VERIFY_URL, send_body
from apps.forms.factories import ensure_form_version
from apps.jobs.factories import JobPostFactory
from core.auth import issue_access_token
from core.crypto import keyed_hash, new_token, token_hash
from core.errors import DomainError
from core.masking import mask_email
from core.normalize import email_hash
from core.testing.asserts import assert_problem
from core.testing.clients import new_session
from core.views import PublicAPIView

pytestmark = pytest.mark.django_db

EMAIL = "ravi.kumar@example.test"


def verify(anon_api, job, sent_code, email=EMAIL):
    anon_api.post(SEND_URL, send_body(job, email), format="json")
    return anon_api.post(
        VERIFY_URL,
        {"purpose": "apply", "email": email, "jobId": str(job.id), "code": sent_code()},
        format="json",
    )


# --- the cookie ------------------------------------------------------------------------------


def test_verify_sets_the_device_cookie_with_the_documented_flags(anon_api, job, sent_code):
    resp = verify(anon_api, job, sent_code)
    assert resp.status_code == 200
    cookie = resp.cookies[access.DEVICE_COOKIE]
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "Lax"
    assert cookie["path"] == "/api/v1/public"
    assert int(cookie["max-age"]) == 30 * 86400
    assert not cookie["secure"], "Secure only in production (B07)"
    # the raw value is only in the cookie: not in the body, not in the database
    raw = cookie.value
    assert raw and raw not in resp.content.decode()
    device = CandidateDevice.objects.get()
    assert device.token_hash == keyed_hash(raw, purpose="device") != raw
    assert device.email_hash == email_hash(EMAIL)
    assert 29 <= (device.expires_at - device.created_at).days <= 30


@override_settings(AUTH_COOKIE_SECURE=True)
def test_the_cookie_is_secure_where_the_setting_says_so(anon_api, job, sent_code):
    resp = verify(anon_api, job, sent_code)
    assert resp.cookies[access.DEVICE_COOKIE]["secure"] is True


def test_a_failed_verify_sets_no_cookie_and_makes_no_device(anon_api, job):
    anon_api.post(SEND_URL, send_body(job), format="json")
    resp = anon_api.post(
        VERIFY_URL,
        {"purpose": "apply", "email": EMAIL, "jobId": str(job.id), "code": "000000"},
        format="json",
    )
    assert resp.status_code == 400 and access.DEVICE_COOKIE not in resp.cookies
    assert CandidateDevice.objects.count() == 0


# --- skipping the code on a trusted device ---------------------------------------------------


def test_a_trusted_device_skips_the_code_and_gets_an_apply_token(
    anon_api, job, sent_code, mail_outbox, clock
):
    verify(anon_api, job, sent_code)
    sent_before = len(mail_outbox)
    clock.shift(seconds=5)
    resp = anon_api.post(SEND_URL, send_body(job), format="json")  # the cookie jar carries hrms_cd
    assert resp.status_code == 200
    body = resp.json()
    assert body["trusted"] is True and "sent" not in body
    assert len(mail_outbox) == sent_before, "no second code"
    eh, job_id = access.read_apply_token(body["applyToken"])
    assert eh == email_hash(EMAIL) and job_id == job.id


def test_the_spelling_of_the_email_does_not_matter_for_trust(anon_api, job, sent_code):
    verify(anon_api, job, sent_code, "ravi.kumar@gmail.com")
    resp = anon_api.post(SEND_URL, send_body(job, "R.avi.Kumar+x@googlemail.com"), format="json")
    assert resp.json().get("trusted") is True


def test_a_device_is_trusted_for_its_own_email_only(anon_api, job, sent_code, mail_outbox, clock):
    verify(anon_api, job, sent_code)
    clock.shift(seconds=61)
    resp = anon_api.post(SEND_URL, send_body(job, "someone.else@example.test"), format="json")
    assert resp.json().get("sent") is True and "trusted" not in resp.json()
    assert mail_outbox.last.to == ["someone.else@example.test"]


def test_an_expired_device_asks_for_a_code_again(anon_api, job, sent_code, mail_outbox, clock):
    verify(anon_api, job, sent_code)
    clock.shift(days=29, hours=23)
    assert anon_api.post(SEND_URL, send_body(job), format="json").json().get("trusted") is True
    clock.shift(hours=1, seconds=5)
    resp = anon_api.post(SEND_URL, send_body(job), format="json")
    assert resp.json().get("sent") is True
    assert len(mail_outbox) == 2


def test_a_forged_or_unknown_cookie_is_not_trusted(anon_api, job, mail_outbox):
    anon_api.cookies[access.DEVICE_COOKIE] = new_token()
    resp = anon_api.post(SEND_URL, send_body(job), format="json")
    assert resp.json().get("sent") is True and len(mail_outbox) == 1


def test_a_trusted_device_is_still_refused_once_the_email_is_blocked(anon_api, job, sent_code):
    verify(anon_api, job, sent_code)
    BlacklistEntryFactory(email=EMAIL)
    resp = anon_api.post(SEND_URL, send_body(job), format="json")
    assert_problem(resp, 403, "APPLICATION_REFUSED")


def test_a_trusted_device_for_a_job_not_accepting_gets_no_apply_token(anon_api, job, sent_code):
    verify(anon_api, job, sent_code)
    job.state = "paused"
    job.save()
    assert_problem(anon_api.post(SEND_URL, send_body(job), format="json"), 409, "JOB_NOT_ACCEPTING")


def test_each_verify_makes_its_own_device_row(anon_api, job, sent_code, clock):
    verify(anon_api, job, sent_code)
    clock.shift(seconds=61)
    anon_api.cookies.clear()
    verify(anon_api, job, sent_code)
    assert CandidateDevice.objects.count() == 2


def test_last_used_moves_at_most_hourly(anon_api, job, sent_code, clock):
    verify(anon_api, job, sent_code)
    first = CandidateDevice.objects.get().last_used_at
    clock.shift(minutes=10)
    anon_api.post(SEND_URL, send_body(job), format="json")
    assert CandidateDevice.objects.get().last_used_at == first
    clock.shift(hours=1)
    anon_api.post(SEND_URL, send_body(job), format="json")
    assert CandidateDevice.objects.get().last_used_at > first


# --- require_trusted_device and OTP_REQUIRED -------------------------------------------------


class _Probe(ProblemExtrasMixin, PublicAPIView):
    """Stands in for a U20 status endpoint: needs a trusted device for the application's email."""

    def get(self, request):
        candidate = CandidateFactory.build(email=request.query_params["email"])
        access.require_trusted_device(
            request, email_hash(candidate.email), masked_email=mask_email(candidate.email)
        )
        return Response({"ok": True})


def _call_probe(email, cookie=None):
    request = APIRequestFactory().get("/probe", {"email": email})
    if cookie:
        request.COOKIES[access.DEVICE_COOKIE] = cookie
    response = _Probe.as_view()(request)
    response.render()
    return response


def test_untrusted_request_gets_otp_required_with_the_masked_email():
    response = _call_probe("status.person@example.test")
    assert response.status_code == 401
    body = response.data
    assert body["code"] == "OTP_REQUIRED"
    assert body["masked_email"] == "st****@example.test"
    assert b"maskedEmail" in response.content  # camelCase on the wire
    assert b"status.person@example.test" not in response.content


def test_trusted_request_passes(anon_api, job, sent_code):
    resp = verify(anon_api, job, sent_code)
    cookie = resp.cookies[access.DEVICE_COOKIE].value
    assert _call_probe(EMAIL, cookie).status_code == 200
    assert _call_probe("not.mine@example.test", cookie).status_code == 401


def test_status_purpose_verify_trusts_the_device_for_the_applications_email(
    anon_api, job, sent_code
):
    candidate = CandidateFactory(email="status.person@example.test")
    application = ApplicationFactory(job_post=job, candidate=candidate)
    raw = new_token()
    application.status_token_hash = token_hash(raw)
    application.save()
    anon_api.post(SEND_URL, {"purpose": "status", "token": raw}, format="json")
    resp = anon_api.post(
        VERIFY_URL, {"purpose": "status", "token": raw, "code": sent_code()}, format="json"
    )
    assert resp.status_code == 200
    cookie = resp.cookies[access.DEVICE_COOKIE].value
    assert _call_probe(candidate.email, cookie).status_code == 200
    # and the next send for this status link needs no code
    again = anon_api.post(SEND_URL, {"purpose": "status", "token": raw}, format="json")
    assert again.json() == {"trusted": True}


# --- apply token -----------------------------------------------------------------------------


def test_apply_token_round_trip_and_binding(company):
    job_a = JobPostFactory(company=company, state="published")
    job_b = JobPostFactory(company=company, state="published")
    eh = email_hash(EMAIL)
    token = access.issue_apply_token(eh, job_a.id)
    assert access.read_apply_token(token) == (eh, job_a.id)
    assert access.read_apply_token(token, job_id=job_a.id) == (eh, job_a.id)
    with pytest.raises(DomainError) as refused:
        access.read_apply_token(token, job_id=job_b.id)
    assert refused.value.code == "APPLY_TOKEN_INVALID"


def test_apply_token_lasts_two_hours(company, clock):
    job = JobPostFactory(company=company, state="published")
    token = access.issue_apply_token(email_hash(EMAIL), job.id)
    clock.shift(hours=1, minutes=59)
    access.read_apply_token(token)
    clock.shift(minutes=1, seconds=1)
    with pytest.raises(DomainError) as refused:
        access.read_apply_token(token)
    assert refused.value.code == "APPLY_TOKEN_INVALID"


@pytest.mark.parametrize("junk", ["", "abc", "a.b.c", "x" * 3000, None])
def test_garbage_is_not_an_apply_token(junk):
    with pytest.raises(DomainError) as refused:
        access.read_apply_token(junk)
    assert refused.value.code == "APPLY_TOKEN_INVALID"


def test_a_tampered_apply_token_is_refused(company):
    job = JobPostFactory(company=company, state="published")
    token = access.issue_apply_token(email_hash(EMAIL), job.id)
    head, payload, signature = token.split(".")
    flipped = signature[:-2] + ("AA" if not signature.endswith("AA") else "BB")
    for bad in (f"{head}.{payload}.{flipped}", f"{head}.{payload}x.{signature}"):
        with pytest.raises(DomainError) as refused:
            access.read_apply_token(bad)
        assert refused.value.code == "APPLY_TOKEN_INVALID"


def test_an_unsigned_or_wrong_algorithm_token_is_refused(company, settings):
    job = JobPostFactory(company=company, state="published")
    claims = {
        "typ": "apply", "eh": email_hash(EMAIL), "job": str(job.id),
        "iat": 1, "exp": 4102444800,
    }  # fmt: skip
    for token in (
        jwt.encode(claims, None, algorithm="none"),
        jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm="HS512"),
        jwt.encode(claims, "another-key-another-key-another-key!", algorithm="HS256"),
    ):
        with pytest.raises(DomainError) as refused:
            access.read_apply_token(token)
        assert refused.value.code == "APPLY_TOKEN_INVALID"


def test_tokens_of_the_wrong_typ_are_refused_as_apply_tokens(company, hr_admin, settings):
    job = JobPostFactory(company=company, state="published")
    eh = email_hash(EMAIL)
    session = new_session(hr_admin)
    access_token, _ = issue_access_token(hr_admin, session)
    form_token = access.issue_form_token(job.id)
    lookalike = jwt.encode(  # right claims, wrong typ
        {"typ": "access", "eh": eh, "job": str(job.id), "iat": 1, "exp": 4102444800},
        settings.JWT_SIGNING_KEY,
        algorithm="HS256",
    )
    for token in (access_token, form_token, lookalike):
        with pytest.raises(DomainError) as refused:
            access.read_apply_token(token)
        assert refused.value.code == "APPLY_TOKEN_INVALID"


def test_an_apply_or_form_token_is_never_an_access_token(api, anon_api, company, hr_admin):
    job = JobPostFactory(company=company, state="published")
    for token in (
        access.issue_apply_token(email_hash(EMAIL), job.id),
        access.issue_form_token(job.id),
    ):
        anon_api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        resp = anon_api.get(f"/api/v1/c/{company.slug}/senders/options")
        assert resp.status_code == 401
        assert resp.json()["code"] == "TOKEN_INVALID"


def test_apply_token_from_the_header(company):
    job = JobPostFactory(company=company, state="published")
    token = access.issue_apply_token(email_hash(EMAIL), job.id)
    request = APIRequestFactory().post("/x", HTTP_X_APPLY_TOKEN=token)
    assert access.apply_token_from_request(request, job_id=job.id)[1] == job.id
    with pytest.raises(DomainError):
        access.apply_token_from_request(APIRequestFactory().post("/x"))


def test_verify_returns_an_apply_token_bound_to_the_job(anon_api, job, company, sent_code):
    other = JobPostFactory(company=company, state="published")
    ensure_form_version(other)
    body = verify(anon_api, job, sent_code).json()
    eh = email_hash(EMAIL)
    assert access.read_apply_token(body["applyToken"], job_id=job.id) == (eh, job.id)
    with pytest.raises(DomainError):
        access.read_apply_token(body["applyToken"], job_id=other.id)


# --- form token ------------------------------------------------------------------------------


def test_form_token_carries_job_and_issue_time(company, clock):
    job = JobPostFactory(company=company, state="published")
    token = access.issue_form_token(job.id)
    parsed = access.read_form_token(token)
    assert parsed.job_id == job.id
    assert parsed.issued_at == dt.datetime(2026, 11, 30, 4, 30, tzinfo=dt.UTC)


def test_form_token_refuses_other_kinds_and_forgeries(company):
    job = JobPostFactory(company=company, state="published")
    assert access.read_form_token(access.issue_apply_token(email_hash(EMAIL), job.id)) is None
    assert access.read_form_token("garbage") is None
    assert access.read_form_token("") is None
    good = access.issue_form_token(job.id)
    assert access.read_form_token(good[:-3] + "abc") is None
