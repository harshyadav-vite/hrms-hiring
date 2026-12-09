"""Helpers for the W3 integration tests (U28).

Candidate calls use ``anon_api`` (or a fresh anonymous client) so the browser state (apply token,
trusted-device cookie) is the one the public pages would hold. Staff calls use ``api(user)``.
"""

from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

import time_machine
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.forms.factories import ensure_form_version
from apps.jobs.factories import JobPostFactory

IST = ZoneInfo("Asia/Kolkata")
CANDIDATE_EMAIL = "w3.candidate@example.test"
CANDIDATE_PHONE = "+919812345678"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
EXE = b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64
# The department segment follows the masters code rule (^[A-Z][A-Z0-9]{1,15}$), so it may hold a
# digit. The brief's [A-Z]+ is narrower; see QUESTION-U28-01 in the status notes.
NUMBER_RE = re.compile(r"^VDTC-[A-Z][A-Z0-9]{1,15}-\d{4}-\d{4}$")
STATUS_LINK_RE = re.compile(r"/status/(?P<token>[A-Za-z0-9_\-]+)$")


def ok(resp, status: int = 200):
    assert resp.status_code == status, f"{resp.status_code}: {resp.content[:400]!r}"
    return resp.json()


def base(company) -> str:
    return f"/api/v1/c/{company.slug}"


def public_base(company) -> str:
    return f"/api/v1/public/companies/{company.slug}"


def frozen_ist(text: str):
    """A frozen clock at an IST wall time in the PAST (``"03-12-2026 10:00"``); tick off."""
    moment = dt.datetime.strptime(text, "%d-%m-%Y %H:%M").replace(tzinfo=IST)
    return time_machine.travel(moment, tick=False)


def open_job(company, **over):
    """A published, public job with its default application form."""
    job = JobPostFactory(company=company, state="published", visibility="public", **over)
    ensure_form_version(job)
    return job


# --- candidate: OTP and apply token -----------------------------------------------------------------


def request_code(anon, job, *, email: str = CANDIDATE_EMAIL, phone: str | None = None):
    body = {"purpose": "apply", "email": email, "jobId": str(job.pk)}
    if phone is not None:
        body["phone"] = phone
    return anon.post("/api/v1/public/otp/send", body, format="json")


def verify_code(anon, job, code: str, *, email: str = CANDIDATE_EMAIL):
    body = {"purpose": "apply", "email": email, "jobId": str(job.pk), "code": code}
    return anon.post("/api/v1/public/otp/verify", body, format="json")


def sign_in_candidate(anon, job, sent_code, *, email: str = CANDIDATE_EMAIL) -> str:
    """Send a code, verify the newest one; returns the apply token and sets the device cookie.
    A browser already trusted for this email gets the apply token from the send (no code)."""
    sent = ok(request_code(anon, job, email=email))
    if sent.get("trusted"):
        token = sent["applyToken"]
    else:
        body = ok(verify_code(anon, job, sent_code(), email=email))
        token = body["applyToken"]
    anon.credentials(HTTP_X_APPLY_TOKEN=token)
    return token


def form_token_aged(anon, job, seconds: int = 30) -> str:
    """A genuine form token issued ``seconds`` ago. The job payload issues it, so the clock is set
    in the past for that one call (the 8-second rule needs an old token; nothing is in the future)."""
    moment = timezone.now() - dt.timedelta(seconds=seconds)
    with time_machine.travel(moment, tick=False):
        return ok(anon.get(f"{public_base_job(job)}"))["formToken"]


def public_base_job(job) -> str:
    return f"/api/v1/public/companies/{job.company.slug}/jobs/{job.slug}"


def fresh_form_token(anon, job) -> str:
    return ok(anon.get(public_base_job(job)))["formToken"]


def upload_resume(anon, job, *, data: bytes = PDF, name: str = "cv.pdf"):
    return anon.post(
        f"/api/v1/public/jobs/{job.pk}/uploads",
        {
            "file": SimpleUploadedFile(name, data, content_type="application/pdf"),
            "questionId": "qresume",
        },
        format="multipart",
    )


def answers(upload_id: str | None = None, *, email: str = CANDIDATE_EMAIL, **over) -> dict:
    body: dict = {
        "qfullname": "Ravi Kumar",
        "qemail": email,
        "qphone": "98765 43210",
        "qdeclaration": True,
    }
    if upload_id:
        body["qresume"] = [{"uploadId": upload_id, "filename": "cv.pdf", "sizeBytes": 1}]
    body.update(over)
    return body


def submit(anon, job, form_token: str, answers_: dict, **extra):
    body = {"formToken": form_token, "answers": answers_, **extra}
    return anon.post(f"/api/v1/public/jobs/{job.pk}/apply", body, format="json")


def apply_now(anon, job, sent_code, *, email: str = CANDIDATE_EMAIL) -> dict:
    """Full happy path for one candidate; returns the 201 body (``number``, ...)."""
    sign_in_candidate(anon, job, sent_code, email=email)
    up = ok(upload_resume(anon, job), 201)
    token = form_token_aged(anon, job)
    return ok(submit(anon, job, token, answers(up["uploadId"], email=email)), 201)


def status_token_from(mails: list[dict]) -> str:
    """The raw status token of the newest application mail (the spy keeps the context)."""
    link = mails[-1]["context"]["status_link"]
    match = STATUS_LINK_RE.search(link)
    assert match, f"no status link in {link!r}"
    return match.group("token")


# --- candidate: status page ------------------------------------------------------------------------


def status_url(token: str) -> str:
    return f"/api/v1/public/applications/{token}"


def trust_device(anon, token: str, sent_code) -> None:
    """Status OTP to the application's own email, then verify: sets the trusted-device cookie."""
    ok(anon.post(f"{status_url(token)}/otp/send", {}, format="json"))
    ok(anon.post(f"{status_url(token)}/otp/verify", {"code": sent_code()}, format="json"))
