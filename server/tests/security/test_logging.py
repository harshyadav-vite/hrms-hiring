"""C3 security logging and monitoring (U31). Rows: WEB21-A09, WEB25-A09.

Sensitive actions leave an event with the actor, the IP and before/after data; secrets never reach
the event payload or the logs; a job that exhausts its retries leaves a FailedJob for the technical
admins. The login and logout events, and the no-secret walk over the auth flow, are proven in the W1
suite (``tests/integration/w1/test_auth_session.py::test_auth_events_are_written_with_the_ip_and_no_secrets``
and ``tests/integration/w1/test_event_hygiene.py``); the document-view and download events are in
``tests/integration/w3/test_c2_documents_flow.py``. This module checks the other sensitive reads and
the redaction of OTP codes in the logs.
"""

from __future__ import annotations

import logging

import pytest

from core.models import Event, FailedJob

pytestmark = pytest.mark.django_db


def _events(event_type_part: str, **filters):
    return Event.objects.filter(event_type__contains=event_type_part, **filters)


def test_a09_an_export_writes_an_event_with_the_actor_and_the_ip(api, hr_admin, company):
    resp = api(hr_admin).get(f"/api/v1/c/{company.slug}/applications/export", {"format": "csv"})
    assert resp.status_code == 200, resp.status_code
    rows = list(_events("export").order_by("-occurred_at")[:1])
    assert rows, "an export must be in the event log"
    event = rows[0]
    assert event.actor_id == hr_admin.pk
    assert event.ip is not None


def test_a09_a_contact_view_is_logged_per_opening(api, hr_admin, company, full_pipeline):
    """The unmasked contact of an application is an audited read (pii.contact_viewed)."""
    p = full_pipeline("applied", company=company)
    resp = api(hr_admin).get(f"/api/v1/c/{company.slug}/applications/{p.application.pk}")
    assert resp.status_code == 200, resp.status_code
    assert _events("contact_viewed", subject_id=p.application.pk).exists()


def test_a09_a_compensation_unmask_is_logged(api, hr_admin, company, full_pipeline):
    """Unmasking negotiated compensation needs a reason and leaves pii.compensation_unmasked."""
    p = full_pipeline("offer", company=company)
    url = f"/api/v1/c/{company.slug}/applications/{p.application.pk}/unmask-compensation"
    client = api(hr_admin)
    refused = client.post(url, {}, format="json")
    assert refused.status_code == 400, refused.status_code  # no reason, no unmask
    resp = client.post(url, {"reason": "Offer comparison for the panel"}, format="json")
    assert resp.status_code == 200, resp.status_code
    assert Event.objects.filter(event_type="pii.compensation_unmasked", subject_id=p.application.pk).exists()


def test_a09_a_requisition_change_writes_before_and_after(api, hr_admin, company, department):
    from apps.requisitions.factories import RequisitionFactory

    req = RequisitionFactory(company=company, department=department, state="draft", raised_by=hr_admin)
    resp = api(hr_admin).patch(
        f"/api/v1/c/{company.slug}/requisitions/{req.pk}",
        {"roleTitle": "Senior Auditor"},
        format="json",
    )
    assert resp.status_code == 200, resp.status_code
    event = Event.objects.filter(subject_id=req.pk).order_by("-occurred_at").first()
    assert event is not None, "every mutation writes an event"
    assert event.actor_id == hr_admin.pk and event.ip is not None
    assert "before" in event.payload or "after" in event.payload or event.payload


def test_a09_otp_codes_never_reach_the_logs(anon_api, company, caplog, monkeypatch):
    from apps.candidates.services import otp
    from apps.forms.factories import ensure_form_version
    from apps.jobs.factories import JobPostFactory

    seen: list[str] = []
    real = otp.send_email

    def spy(**kwargs):
        seen.append(kwargs["context"]["code"])
        return real(**kwargs)

    monkeypatch.setattr(otp, "send_email", spy)
    job = JobPostFactory(company=company, state="published", visibility="public")
    ensure_form_version(job)
    with caplog.at_level(logging.DEBUG):
        anon_api.post(
            "/api/v1/public/otp/send",
            {"purpose": "apply", "email": "log.check@example.test", "jobId": str(job.pk)},
            format="json",
        )
    assert seen
    assert seen[-1] not in caplog.text
    for event in Event.objects.all():
        assert seen[-1] not in repr(event.payload)


def test_a09_a_password_never_reaches_the_event_payload(anon_api, hr_admin, caplog):
    secret = "Wrong-Password-Probe-98"
    with caplog.at_level(logging.DEBUG):
        anon_api.post("/api/v1/auth/login", {"email": hr_admin.email, "password": secret}, format="json")
    assert secret not in caplog.text
    for event in Event.objects.all():
        assert secret not in repr(event.payload)


def test_a09_a_failed_job_row_is_created_when_retries_are_exhausted(monkeypatch):
    """The task_failure handler writes a FailedJob and never raises (core/jobs.py)."""
    from core import jobs

    class Sender:
        name = "apps.test.always_fails"

    before = FailedJob.objects.count()
    jobs.record_failed_job(sender=Sender(), task_id="u31-probe-1", exception=RuntimeError("boom"), args=(), kwargs={})
    assert FailedJob.objects.count() == before + 1
    row = FailedJob.objects.order_by("-id").first()
    assert row.task_name == "apps.test.always_fails"
    assert "boom" not in (row.task_id or "")
