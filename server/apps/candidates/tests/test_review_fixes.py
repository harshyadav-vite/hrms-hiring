"""U15 security review fixes: single-use form token (M1), one live code under concurrent sends (L1),
forget_devices (L4), default ports in Origin (L5), one winner under concurrent verify (L6)."""

from __future__ import annotations

import threading

import jwt
import pytest
from django.db import connection, transaction

from apps.candidates import access
from apps.candidates.models import CandidateDevice, EmailOtp, UsedFormToken
from apps.candidates.public_views import normalise_origin
from apps.candidates.services import otp
from apps.candidates.services.devices import forget_devices
from apps.candidates.tests.conftest import SEND_URL, VERIFY_URL, send_body
from apps.jobs.factories import JobPostFactory
from core.errors import DomainError
from core.models import Event
from core.normalize import email_hash

EMAIL = "ravi.kumar@example.test"


def verify_body(job, code, email=EMAIL):
    return {"purpose": "apply", "email": email, "jobId": str(job.id), "code": code}


# --- M1: the form token is single use -----------------------------------------------------------


@pytest.mark.django_db
class TestFormToken:
    def test_every_token_has_its_own_id_and_two_hours(self, company, clock):
        job = JobPostFactory(company=company, state="published")
        first, second = access.issue_form_token(job.id), access.issue_form_token(job.id)
        a, b = access.read_form_token(first), access.read_form_token(second)
        assert a.jti and b.jti and a.jti != b.jti
        clock.shift(hours=1, minutes=59)
        assert access.read_form_token(first) is not None
        clock.shift(minutes=1, seconds=1)
        assert access.read_form_token(first) is None

    def test_the_job_detail_hands_out_a_fresh_token_each_time(self, anon_api, company, job):
        url = f"/api/v1/public/companies/{company.slug}/jobs/{job.slug}"
        tokens = [anon_api.get(url).json()["formToken"] for _ in range(2)]
        assert tokens[0] != tokens[1]
        assert access.read_form_token(tokens[0]).job_id == job.id

    def test_a_token_without_an_id_is_refused(self, company, settings):
        job = JobPostFactory(company=company, state="published")
        old = jwt.encode(
            {"typ": "form", "job": str(job.id), "iat": 1, "exp": 4102444800},
            settings.JWT_SIGNING_KEY,
            algorithm="HS256",
        )
        assert access.read_form_token(old) is None

    def test_consume_records_the_use_and_a_second_use_is_refused(self, company):
        job = JobPostFactory(company=company, state="published")
        eh = email_hash(EMAIL)
        raw = access.issue_form_token(job.id)
        token = access.consume_form_token(raw, job.id, eh)
        row = UsedFormToken.objects.get()
        assert (row.jti, row.job_id, row.email_hash) == (token.jti, job.id, eh)
        with pytest.raises(DomainError) as again:
            access.consume_form_token(raw, job.id, eh)
        assert again.value.code == "FORM_TOKEN_INVALID"
        # another person cannot use the same token either
        with pytest.raises(DomainError) as other:
            access.consume_form_token(raw, job.id, email_hash("someone.else@example.test"))
        assert other.value.code == "FORM_TOKEN_INVALID"
        assert UsedFormToken.objects.count() == 1

    def test_consume_refuses_another_job_other_kinds_junk_and_no_email(self, company):
        job = JobPostFactory(company=company, state="published")
        other = JobPostFactory(company=company, state="published")
        eh = email_hash(EMAIL)
        raw = access.issue_form_token(job.id)
        for bad, job_id, email in (
            (raw, other.id, eh),
            (access.issue_apply_token(eh, job.id), job.id, eh),
            ("junk", job.id, eh),
            ("", job.id, eh),
            (raw, job.id, ""),
        ):
            with pytest.raises(DomainError) as refused:
                access.consume_form_token(bad, job_id, email)
            assert refused.value.code == "FORM_TOKEN_INVALID"
        assert UsedFormToken.objects.count() == 0
        access.consume_form_token(raw, job.id, eh)  # the refusals did not spend it

    def test_a_failed_submit_gives_the_token_back(self, company):
        job = JobPostFactory(company=company, state="published")
        eh = email_hash(EMAIL)
        raw = access.issue_form_token(job.id)

        class Boom(Exception):
            pass

        with pytest.raises(Boom), transaction.atomic():
            access.consume_form_token(raw, job.id, eh)
            raise Boom  # the submit failed after the token was spent
        assert UsedFormToken.objects.count() == 0
        access.consume_form_token(raw, job.id, eh)

    def test_an_expired_token_cannot_be_consumed(self, company, clock):
        job = JobPostFactory(company=company, state="published")
        raw = access.issue_form_token(job.id)
        clock.shift(hours=2, seconds=5)
        with pytest.raises(DomainError):
            access.consume_form_token(raw, job.id, email_hash(EMAIL))


# --- L4: forget_devices --------------------------------------------------------------------------


@pytest.mark.django_db
class TestForgetDevices:
    def test_removes_every_device_and_live_code_of_that_email_only(
        self, anon_api, job, sent_code, clock
    ):
        eh = email_hash(EMAIL)
        anon_api.post(SEND_URL, send_body(job), format="json")
        anon_api.post(VERIFY_URL, verify_body(job, sent_code()), format="json")
        clock.shift(seconds=61)
        anon_api.post(SEND_URL, send_body(job, "other@example.test"), format="json")
        access.issue_device(eh)
        access.issue_device(email_hash("other@example.test"))
        EmailOtp.objects.filter(email_hash=eh).update(consumed_at=None)
        assert CandidateDevice.objects.filter(email_hash=eh).count() == 2

        assert forget_devices(eh) == 2
        assert CandidateDevice.objects.filter(email_hash=eh).count() == 0
        assert not EmailOtp.objects.filter(email_hash=eh, consumed_at__isnull=True).exists()
        assert CandidateDevice.objects.count() == 1, "another address keeps its device"
        assert EmailOtp.objects.filter(consumed_at__isnull=True).count() == 1
        assert Event.objects.filter(event_type="candidates.device.forgotten").count() == 1

    def test_the_browser_is_asked_for_a_code_again(self, anon_api, job, sent_code, clock):
        anon_api.post(SEND_URL, send_body(job), format="json")
        anon_api.post(VERIFY_URL, verify_body(job, sent_code()), format="json")
        assert anon_api.post(SEND_URL, send_body(job), format="json").json().get("trusted") is True
        forget_devices(email_hash(EMAIL))
        clock.shift(seconds=61)
        resp = anon_api.post(SEND_URL, send_body(job), format="json")
        assert resp.json().get("sent") is True and "trusted" not in resp.json()

    def test_is_safe_to_call_twice_and_with_nothing(self):
        assert forget_devices("") == 0
        assert forget_devices(email_hash("nobody@example.test")) == 0
        assert forget_devices(email_hash("nobody@example.test")) == 0


# --- L5: default ports in Origin ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://vdtc.co.in", "https://vdtc.co.in"),
        ("https://vdtc.co.in:443", "https://vdtc.co.in"),
        ("http://vdtc.co.in:80", "http://vdtc.co.in"),
        ("HTTPS://VDTC.co.in:443", "https://vdtc.co.in"),
        ("https://vdtc.co.in:8443", "https://vdtc.co.in:8443"),
        ("https://vdtc.co.in:80", "https://vdtc.co.in:80"),  # 80 is not the https default
        ("http://vdtc.co.in:443", "http://vdtc.co.in:443"),
        ("http://localhost:5173", "http://localhost:5173"),
        ("https://[::1]:443", "https://[::1]"),
        ("null", ""),
        ("", ""),
        ("vdtc.co.in", ""),
        ("https://vdtc.co.in:99999", ""),
        ("https://vdtc.co.in:abc", ""),
    ],
)
def test_normalise_origin(raw, expected):
    assert normalise_origin(raw) == expected


@pytest.mark.django_db
class TestOriginPorts:
    URL = "/api/v1/public/companies/vdtc/jobs"

    def test_stored_default_port_matches_a_request_without_it(self, anon_api, company, job):
        company.allowed_origins = ["https://careers.example.org:443"]
        company.save()
        assert anon_api.get(self.URL, HTTP_ORIGIN="https://careers.example.org").status_code == 200

    def test_request_with_default_port_matches_a_stored_origin_without_it(
        self, anon_api, company, job
    ):
        assert anon_api.get(self.URL, HTTP_ORIGIN="https://vdtc.co.in:443").status_code == 200

    def test_a_different_port_is_a_different_origin(self, anon_api, company, job):
        for origin in ("https://vdtc.co.in:8443", "https://vdtc.co.in:80", "http://vdtc.co.in:443"):
            resp = anon_api.get(self.URL, HTTP_ORIGIN=origin)
            assert resp.status_code == 403, origin
            assert resp.json()["code"] == "ORIGIN_NOT_ALLOWED"


# --- L3 at the OTP door --------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_invalid_international_domain_is_a_400_and_sends_nothing(anon_api, job, mail_outbox):
    resp = anon_api.post(SEND_URL, send_body(job, "a@bü..cher.de"), format="json")
    assert resp.status_code == 400 and resp.json()["code"] == "VALIDATION_ERROR"
    assert len(mail_outbox) == 0


@pytest.mark.django_db
def test_a_blocked_idn_address_is_blocked_in_either_spelling(anon_api, job, mail_outbox):
    from apps.blacklist.factories import BlacklistEntryFactory

    BlacklistEntryFactory(email="a@xn--bcher-kva.de")
    resp = anon_api.post(SEND_URL, send_body(job, "A@Bücher.de"), format="json")
    assert resp.status_code == 403 and resp.json()["code"] == "APPLICATION_REFUSED"
    assert len(mail_outbox) == 0


# --- L1 / L6: concurrency ------------------------------------------------------------------------


def _start(*targets):
    threads = [threading.Thread(target=t) for t in targets]
    for thread in threads:
        thread.start()
    return threads


@pytest.mark.django_db(transaction=True)
def test_simultaneous_sends_leave_one_live_code(company, job, monkeypatch, mail_outbox):
    inside, release = threading.Event(), threading.Event()
    real_send = otp.send_email
    state = {"first": True}

    def slow_send(**kwargs):
        if state["first"]:  # the first sender stops here, holding its half-finished send
            state["first"] = False
            inside.set()
            release.wait(10)
        return real_send(**kwargs)

    monkeypatch.setattr(otp, "send_email", slow_send)
    results: dict[str, str] = {}

    def run(name):
        def go():
            try:
                otp.request_otp(email=EMAIL, purpose="apply", job=job, ip="9.9.9.9", screened=True)
                results[name] = "ok"
            except DomainError as exc:
                results[name] = exc.code
            finally:
                connection.close()

        return go

    first = _start(run("first"))
    assert inside.wait(10)
    second = _start(run("second"))  # now waiting on the address lock
    threading.Event().wait(0.7)
    release.set()
    for thread in first + second:
        thread.join(15)

    assert results == {"first": "ok", "second": "OTP_RESEND_TOO_SOON"}
    assert EmailOtp.objects.count() == 1
    assert EmailOtp.objects.filter(consumed_at__isnull=True).count() == 1
    assert len(mail_outbox.for_type("otp_code")) == 1


@pytest.mark.django_db(transaction=True)
def test_only_one_of_two_simultaneous_verifies_succeeds(company, job, sent_code):
    otp.request_otp(email=EMAIL, purpose="apply", job=job, ip="9.9.9.9")
    code = sent_code()
    barrier = threading.Barrier(2)
    results: list[str] = []
    lock = threading.Lock()

    def verify():
        try:
            barrier.wait(10)
            otp.verify_otp(email=EMAIL, purpose="apply", code=code, ip="1.1.1.1", job=job)
            outcome = "ok"
        except DomainError as exc:
            outcome = exc.code
        finally:
            connection.close()
        with lock:
            results.append(outcome)

    for thread in _start(verify, verify):
        thread.join(20)

    assert sorted(results) == ["OTP_INVALID", "ok"]
    assert CandidateDevice.objects.count() == 1
    assert EmailOtp.objects.get().consumed_at is not None
