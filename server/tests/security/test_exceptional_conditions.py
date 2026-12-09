"""C3 mishandling of exceptional conditions (U31). Row: WEB25-A10 (OWASP A10:2025).

Forced failures answer problem+json with a code and a traceId and never show internals; a failed
business write leaves no partial row (the transaction rolls back); a LibreOffice timeout or absence
is a PDF_CONVERSION_FAILED, not a hang or a 500 with details; an SMTP failure leaves the message
queued or failed, never lost and never marked sent.
"""

from __future__ import annotations

import json
import subprocess

import pytest
from django.db import OperationalError

from core.errors import DomainError
from core.pdf import convert

pytestmark = pytest.mark.django_db


def _assert_problem(resp, status: int = 500):
    assert resp.status_code == status, resp.status_code
    assert resp["Content-Type"].startswith("application/problem+json")
    body = json.loads(resp.content)
    assert body.get("code"), body
    assert body.get("traceId") or body.get("trace_id"), body
    text = resp.content.decode()
    assert "Traceback" not in text
    assert "db down" not in text
    assert "File \"" not in text


def test_a10_a_forced_database_error_answers_problem_json_with_a_trace_id(
    api, hr_admin, company, department, monkeypatch
):
    from apps.requisitions import selectors
    from apps.requisitions.factories import RequisitionFactory

    req = RequisitionFactory(company=company, department=department, state="draft", raised_by=hr_admin)

    def db_down(*_a, **_k):
        raise OperationalError("db down: connection reset")

    monkeypatch.setattr(selectors, "get_detail", db_down)
    client = api(hr_admin)
    client.raise_request_exception = False
    resp = client.get(f"/api/v1/c/{company.slug}/requisitions/{req.pk}")
    _assert_problem(resp, 500)


@pytest.mark.xfail(
    strict=True,
    reason="BUG-U31-03: a requisition POST that answers 500 after the write leaves the row committed (no rollback)",
)
def test_a10_a_failed_write_leaves_no_partial_row(api, hr_admin, company, department, monkeypatch):
    """The requisition is written, then the response step fails: the write must roll back."""
    from apps.requisitions import selectors
    from apps.requisitions.models import Requisition

    before = Requisition.objects.filter(company=company).count()

    reached: list[bool] = []

    def boom(*_a, **_k):
        reached.append(True)
        raise RuntimeError("response step failed")

    monkeypatch.setattr(selectors, "payload_for_id", boom)
    client = api(hr_admin)
    client.raise_request_exception = False
    from tests.integration.w2.helpers import requisition_body

    body = requisition_body(department, roleTitle="Partial Write Probe")
    resp = client.post(f"/api/v1/c/{company.slug}/requisitions", body, format="json")
    assert reached, "the request must reach the step after the write (check the body keys)"
    assert resp.status_code >= 500, resp.status_code
    assert Requisition.objects.filter(company=company).count() == before, "a failed request left a row"


def test_a10_a_storage_failure_on_export_answers_a_problem_not_a_partial_file(
    api, hr_admin, company, monkeypatch
):
    from core import exporter

    def disk_full(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(exporter, "build_csv", disk_full)
    client = api(hr_admin)
    client.raise_request_exception = False
    resp = client.get(f"/api/v1/c/{company.slug}/applications/export", {"format": "csv"})
    assert resp.status_code >= 500, resp.status_code
    assert b"No space left" not in resp.content


def test_a10_libreoffice_missing_is_a_conversion_failure_not_a_crash(settings, monkeypatch):
    from tests.integration.w2.helpers import docx_bytes

    settings.SOFFICE_PATH = "/nonexistent/soffice-u31"
    with pytest.raises(DomainError) as excinfo:
        convert.docx_to_pdf(docx_bytes(["Hello"]))
    assert excinfo.value.code == "PDF_CONVERSION_FAILED"


def test_a10_libreoffice_timeout_is_a_conversion_failure(monkeypatch):
    """A conversion that never finishes is killed at the timeout and answered PDF_CONVERSION_FAILED."""
    from tests.integration.w2.helpers import docx_bytes

    class HungProcess:
        returncode = None

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired(cmd="soffice", timeout=timeout or 0)

        def poll(self):
            return None

    monkeypatch.setattr(convert.subprocess, "Popen", lambda *a, **k: HungProcess())
    monkeypatch.setattr(convert, "_kill_tree", lambda proc: None)
    monkeypatch.setattr(convert, "soffice_path", lambda: "soffice-u31")
    with pytest.raises(DomainError) as excinfo:
        convert.docx_to_pdf(docx_bytes(["Hello"]), timeout=1)
    assert excinfo.value.code == "PDF_CONVERSION_FAILED"


def test_a10_an_smtp_failure_keeps_the_message_queued_or_failed(anon_api, company, monkeypatch):
    """The OTP mail hits a dead transport: the request is answered, the message is not lost or 'sent'."""
    from apps.forms.factories import ensure_form_version
    from apps.jobs.factories import JobPostFactory
    from core.messaging import registry
    from core.messaging.transports import TransportError
    from core.models import OutboundMessage

    class DeadTransport:
        def send(self, envelope):
            raise TransportError("smtp server unreachable")

    monkeypatch.setattr(registry, "get_transport", lambda name, creds: DeadTransport())
    job = JobPostFactory(company=company, state="published", visibility="public")
    ensure_form_version(job)
    anon_api.raise_request_exception = False
    resp = anon_api.post(
        "/api/v1/public/otp/send",
        {"purpose": "apply", "email": "smtp.down@example.test", "jobId": str(job.pk)},
        format="json",
    )
    assert resp.status_code < 500, resp.status_code
    rows = OutboundMessage.objects.filter(email_type__icontains="otp").order_by("-queued_at")
    assert rows.exists(), "the message must be kept"
    assert all(r.state != OutboundMessage.STATE_SENT for r in rows)
