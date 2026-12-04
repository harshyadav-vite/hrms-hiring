"""Helpers for the apply and status tests: a candidate browser (apply token + trusted device), file
bytes, aged form tokens and a submit helper. Not a test module."""

from __future__ import annotations

import datetime as dt
import uuid

import jwt
from django.conf import settings
from django.utils import timezone

from apps.candidates import access
from apps.forms.factories import application_schema
from core.crypto import new_token
from core.normalize import email_hash
from core.testing.clients import anonymous_client

EMAIL = "ravi.kumar@example.test"
PHONE = "+919876543210"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
DECLARATION = "I declare that the information I have given is true."


def aged_form_token(job, seconds: int = 30) -> str:
    """A genuine form token issued ``seconds`` ago (the 8-second rule needs old ones)."""
    issued = timezone.now() - dt.timedelta(seconds=seconds)
    claims = {
        "typ": access.FORM_TYP,
        "jti": new_token(16),
        "job": str(job.pk),
        "iat": int(issued.timestamp()),
        "exp": int((issued + dt.timedelta(hours=2)).timestamp()),
    }
    return jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm="HS256")


def candidate_browser(job, email: str = EMAIL, *, trusted: bool = True):
    """A client that has passed the email code for ``email``: apply token header + device cookie."""
    client = anonymous_client()
    eh = email_hash(email)
    client.credentials(HTTP_X_APPLY_TOKEN=access.issue_apply_token(eh, job.pk))
    if trusted:
        client.cookies[access.DEVICE_COOKIE] = access.issue_device(eh)
    return client


def upload(client, job, *, question_id="qresume", name="cv.pdf", data=PDF, **extra):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return client.post(
        f"/api/v1/public/jobs/{job.pk}/uploads",
        {"file": SimpleUploadedFile(name, data), "questionId": question_id},
        format="multipart",
        **extra,
    )


def answers_for(upload_id: str | None, *, email: str = EMAIL, **over) -> dict:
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


def submit(client, job, answers: dict, *, token: str | None = None, extra=None, **headers):
    body = {"formToken": token or aged_form_token(job), "answers": answers, **(extra or {})}
    return client.post(f"/api/v1/public/jobs/{job.pk}/apply", body, format="json", **headers)


def apply_once(client, job, *, email: str = EMAIL, token: str | None = None, extra=None):
    """Upload a resume and submit it; returns the submit response."""
    uploaded = upload(client, job)
    assert uploaded.status_code == 201, uploaded.content
    return submit(
        client, job, answers_for(uploaded.json()["uploadId"], email=email), token=token, extra=extra
    )


def schema_with(extra: list[dict]) -> dict:
    return application_schema(extra)


def new_key() -> str:
    return uuid.uuid4().hex
