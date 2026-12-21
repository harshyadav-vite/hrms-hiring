"""C4 (U43): the known gaps of an inactive company (FOLLOWUPS AS-265 and the U41 review).

Expected behaviour (AS-281, U61): on a deactivated company a candidate's write on an open
application is refused with 409 ``COMPANY_INACTIVE``. The writes are withdraw, offer accept and
decline, document upload, answer, remove-file and submit, and interview confirm and decline. Reads
stay allowed (C3). The scheduled reminders (interview evening reminder, document due reminder) skip
an inactive company.

Each gap has a positive control on an active company where practical, so a broken setup cannot pass
as "refused". Until U61 merges, the inactive cases are ``xfail(strict=True)`` with their BUG id; when
U61 merges they must pass and the marks are removed.
"""

from __future__ import annotations

import datetime as dt

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.applications.pipeline import build_full_pipeline
from apps.companies.models import Company
from apps.documents import common
from apps.documents.models import DocumentRequest
from apps.documents.reminders import send_due_reminders
from apps.interviews.factories import InterviewFactory
from apps.interviews.services.reminders import send_evening_reminders
from apps.offers.models import OfferLetter
from core.models import Document, OutboundMessage
from tests.integration.v16_add_company.helpers import (
    IST,
    in_ist,
    status_token,
    tomorrow_10am,
    trusted_browser,
)
from tests.integration.w2.helpers import pdf_bytes

pytestmark = pytest.mark.django_db

AS281 = "AS-281/AS-265: candidate writes on an inactive company answer 409 COMPANY_INACTIVE"
REMIND = "U41 review: reminders must not be sent for an inactive company"


def assert_company_inactive(resp) -> None:
    assert resp.status_code == 409, f"{resp.status_code}: {resp.content[:300]!r}"
    assert resp.json()["code"] == "COMPANY_INACTIVE"


def _deactivate(company: Company) -> None:
    """Flip the flag directly: the lifecycle API refuses while a job is published, and these
    applications sit on a published job (the state the gap is about)."""
    Company.objects.filter(pk=company.pk).update(status="inactive")


def _open_offer(company: Company):
    p = build_full_pipeline("offer", company=company)
    assert p.application.is_open and p.application.withdrawn_at is None
    return p


def _url(token: str, tail: str) -> str:
    return f"/api/v1/public/applications/{token}{tail}"


# --- withdraw ---------------------------------------------------------------------------------------


def test_control_a_candidate_can_withdraw_on_an_active_company(anon_api, third):
    p = _open_offer(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), "/withdraw"), {}, format="json"
    )
    assert resp.status_code == 200, resp.content[:300]
    p.application.refresh_from_db()
    assert p.application.withdrawn_at is not None


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-01: {AS281}; withdraw is accepted")
def test_withdraw_is_refused_on_an_inactive_company(anon_api, third):
    p = _open_offer(third)
    _deactivate(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), "/withdraw"), {}, format="json"
    )
    assert_company_inactive(resp)
    p.application.refresh_from_db()
    assert p.application.withdrawn_at is None


# --- offer accept and decline -------------------------------------------------------------------------


def test_control_a_candidate_can_accept_an_offer_on_an_active_company(anon_api, third):
    p = _open_offer(third)
    letter = OfferLetter.objects.get(application=p.application)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), "/offer/accept"),
        {"accept": True, "fullName": p.candidate.full_name},
        format="json",
    )
    assert resp.status_code == 200, resp.content[:300]
    letter.refresh_from_db()
    assert letter.state == "accepted"


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-02: {AS281}; offer accept is accepted")
def test_offer_accept_is_refused_on_an_inactive_company(anon_api, third):
    p = _open_offer(third)
    letter = OfferLetter.objects.get(application=p.application)
    _deactivate(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), "/offer/accept"),
        {"accept": True, "fullName": p.candidate.full_name},
        format="json",
    )
    assert_company_inactive(resp)
    letter.refresh_from_db()
    assert letter.state != "accepted"


def test_control_a_candidate_can_decline_an_offer_on_an_active_company(anon_api, third):
    p = _open_offer(third)
    letter = OfferLetter.objects.get(application=p.application)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), "/offer/decline"), {"reason": "Other offer"}, format="json"
    )
    assert resp.status_code == 200, resp.content[:300]
    letter.refresh_from_db()
    assert letter.state == "declined"


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-03: {AS281}; offer decline is accepted")
def test_offer_decline_is_refused_on_an_inactive_company(anon_api, third):
    p = _open_offer(third)
    letter = OfferLetter.objects.get(application=p.application)
    _deactivate(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), "/offer/decline"), {"reason": "Other offer"}, format="json"
    )
    assert_company_inactive(resp)
    letter.refresh_from_db()
    assert letter.state != "declined"


# --- document upload, answer, remove-file, submit -----------------------------------------------------


def _documents_request(company: Company):
    p = build_full_pipeline("documents", company=company)
    dr = DocumentRequest.objects.get(application=p.application)
    item = next(
        qid
        for qid, q in common.question_map(dr.snapshot).items()
        if q.get("type") == common.FILE_TYPE
    )
    return p, dr, item


def _upload(anon, p, item):
    return trusted_browser(anon, p.candidate).post(
        _url(status_token(p.application), "/documents/uploads"),
        {
            "itemId": item,
            "file": SimpleUploadedFile("scan.pdf", pdf_bytes(), content_type="application/pdf"),
        },
        format="multipart",
    )


def test_control_a_candidate_can_upload_a_document_on_an_active_company(anon_api, third):
    p, _dr, item = _documents_request(third)
    before = Document.objects.filter(company=third).count()
    resp = _upload(anon_api, p, item)
    assert resp.status_code == 201, resp.content[:300]
    assert Document.objects.filter(company=third).count() == before + 1


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-04: {AS281}; document upload is accepted")
def test_document_upload_is_refused_on_an_inactive_company(anon_api, third):
    p, _dr, item = _documents_request(third)
    _deactivate(third)
    before = Document.objects.filter(company=third).count()
    resp = _upload(anon_api, p, item)
    assert_company_inactive(resp)
    assert Document.objects.filter(company=third).count() == before


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-07: {AS281}; document submit is accepted")
def test_document_submit_is_refused_on_an_inactive_company(anon_api, third):
    p, dr, _item = _documents_request(third)
    _deactivate(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), "/documents/submit"), {}, format="json"
    )
    assert_company_inactive(resp)
    dr.refresh_from_db()
    assert dr.state != "submitted"


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-08: {AS281}; document item answer is accepted")
def test_document_answer_is_refused_on_an_inactive_company(anon_api, third):
    p, _dr, item = _documents_request(third)
    _deactivate(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), f"/documents/items/{item}/value"),
        {"value": "Answer"},
        format="json",
    )
    assert_company_inactive(resp)


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-09: {AS281}; remove-file is accepted")
def test_document_remove_file_is_refused_on_an_inactive_company(anon_api, third):
    p, _dr, item = _documents_request(third)
    _deactivate(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), f"/documents/items/{item}/remove-file"),
        {},
        format="json",
    )
    assert_company_inactive(resp)


# --- interview confirm and decline ---------------------------------------------------------------------


def _invited(company: Company):
    p = build_full_pipeline("applied", company=company)
    interview = InterviewFactory(
        application=p.application, starts_at=tomorrow_10am(), state="scheduled"
    )
    return p, interview


def test_control_a_candidate_can_confirm_an_interview_on_an_active_company(anon_api, third):
    p, interview = _invited(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), f"/interviews/{interview.pk}/confirm"), {}, format="json"
    )
    assert resp.status_code == 200, resp.content[:300]


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-10: {AS281}; interview confirm is accepted")
def test_interview_confirm_is_refused_on_an_inactive_company(anon_api, third):
    p, interview = _invited(third)
    _deactivate(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), f"/interviews/{interview.pk}/confirm"), {}, format="json"
    )
    assert_company_inactive(resp)


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-11: {AS281}; interview decline is accepted")
def test_interview_decline_is_refused_on_an_inactive_company(anon_api, third):
    p, interview = _invited(third)
    _deactivate(third)
    resp = trusted_browser(anon_api, p.candidate).post(
        _url(status_token(p.application), f"/interviews/{interview.pk}/decline"),
        {"reason": "Clash with another commitment"},
        format="json",
    )
    assert_company_inactive(resp)


# --- reminders -------------------------------------------------------------------------------------


def _interview_tomorrow(company: Company):
    p = build_full_pipeline("applied", company=company)
    InterviewFactory(application=p.application, starts_at=tomorrow_10am(), state="scheduled")
    return p


def test_control_the_evening_reminder_is_sent_for_an_active_company(third):
    _interview_tomorrow(third)
    before = OutboundMessage.objects.filter(company=third).count()
    outcome = send_evening_reminders(now=timezone.now())
    assert outcome["sent"] >= 1, outcome
    assert OutboundMessage.objects.filter(company=third).count() > before


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-05: {REMIND}; evening reminder is sent")
def test_evening_reminder_is_not_sent_for_an_inactive_company(third):
    _interview_tomorrow(third)
    _deactivate(third)
    before = OutboundMessage.objects.filter(company=third).count()
    outcome = send_evening_reminders(now=timezone.now())
    assert outcome["sent"] == 0, outcome
    assert OutboundMessage.objects.filter(company=third).count() == before


def _due_in_two_days(company: Company):
    p = build_full_pipeline("documents", company=company)
    today = timezone.localtime(timezone.now(), IST).date()
    DocumentRequest.objects.filter(application=p.application).update(
        due_at=in_ist(today + dt.timedelta(days=2), 12)
    )
    return p


def test_control_the_document_reminder_is_sent_for_an_active_company(third):
    _due_in_two_days(third)
    before = OutboundMessage.objects.filter(company=third).count()
    counts = send_due_reminders()
    assert counts["sent"] >= 1, counts
    assert OutboundMessage.objects.filter(company=third).count() > before


@pytest.mark.xfail(strict=True, reason=f"BUG-U43-06: {REMIND}; document reminder is sent")
def test_document_reminder_is_not_sent_for_an_inactive_company(third):
    _due_in_two_days(third)
    _deactivate(third)
    before = OutboundMessage.objects.filter(company=third).count()
    counts = send_due_reminders()
    assert counts["sent"] == 0, counts
    assert OutboundMessage.objects.filter(company=third).count() == before
