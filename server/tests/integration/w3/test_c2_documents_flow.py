"""C2 documents flow over HTTP (U28): the gate, the request with its default due date, candidate
uploads within the item limits, submit, send-back with one mail, re-upload, verify, the refusal
after verification (I02) and the due reminder (two days before, once).

The candidate's browser is the status token plus a trusted-device cookie for the candidate's own
email, issued inside the same clock block. Requests that need a due date in the future use a
frozen clock in the past (01-12-2026), never a future one.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from apps.applications.pipeline import build_full_pipeline
from apps.candidates import access
from apps.candidates.status_links import status_link_for
from apps.documents import common
from apps.documents.models import DocumentChecklist, DocumentRequest, DocumentSubmission
from apps.documents.reminders import send_due_reminders
from apps.interviews.factories import InterviewDecisionFactory
from core.models import OutboundMessage
from core.testing.asserts import assert_no_internal_fields, assert_problem
from tests.integration.w3.helpers import EXE, PDF, base, frozen_ist, ok

pytestmark = pytest.mark.django_db

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _checklist(*ids: str) -> dict:
    """Three file items with ids the form engine accepts (6-24 chars, starting s, q or o). The
    factory's own checklist has one file item and short ids, so it is replaced for these tests."""
    items = [
        {
            "id": item_id,
            "type": "file",
            "label": label,
            "required": True,
            "pii": "pii",
            "validation": {"accept": ["pdf", "jpg"], "maxSizeMb": 5, "maxFiles": 1},
        }
        for item_id, label in zip(ids, ("PAN card", "Aadhaar card", "Passport"), strict=True)
    ]
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [{"id": "sidentity1", "title": "Identity", "items": items}],
    }


def _decided(company, *, qualified: bool = True):
    """An applicant in the Interview stage; a qualified decision with a score unless told not."""
    p = build_full_pipeline("interview", company=company)
    DocumentChecklist.objects.filter(pk=p.checklist.pk).update(
        schema=_checklist("qpanpan1", "qaadhaar1", "qpassport1")
    )
    if qualified:
        InterviewDecisionFactory(
            interview=p.interview,
            round_no=p.interview.round_no,
            decision="qualified",
            score=Decimal("7.5"),
        )
    return p


def _request(api, hr_admin, company, p, **body):
    return api(hr_admin).post(
        f"{base(company)}/applications/{p.application.pk}/document-requests", body, format="json"
    )


def _token(p) -> str:
    return status_link_for(p.application).rsplit("/status/", 1)[1]


def _browser(anon_api, p):
    anon_api.cookies[access.DEVICE_COOKIE] = access.issue_device(p.candidate.email_hash)
    return anon_api


def _docs(p) -> str:
    return f"/api/v1/public/applications/{_token(p)}/documents"


def _file_items(doc_request) -> list[str]:
    snapshot = doc_request.snapshot
    return [
        qid for qid, q in common.question_map(snapshot).items() if q.get("type") == common.FILE_TYPE
    ]


def _upload(client, p, item_id, *, data=PDF, name="scan.pdf"):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return client.post(
        f"{_docs(p)}/uploads",
        {"itemId": item_id, "file": SimpleUploadedFile(name, data, content_type="application/pdf")},
        format="multipart",
    )


def _submission(doc_request, item_id) -> DocumentSubmission:
    return DocumentSubmission.objects.get(request=doc_request, item_id=item_id)


# --- gate and default due date -----------------------------------------------------------------------


def test_gate_refuses_a_request_without_a_qualified_decision(api, hr_admin, company):
    p = _decided(company, qualified=False)
    resp = _request(api, hr_admin, company, p)
    assert_problem(resp, 409, "GATE_NOT_MET")
    assert not DocumentRequest.objects.filter(application=p.application).exists()


def test_default_due_date_is_seven_days_out_in_ist(api, hr_admin, company):
    p = _decided(company)
    body = ok(_request(api, hr_admin, company, p), 201)
    assert body["dueDate"] == (dt.datetime.now(IST).date() + dt.timedelta(days=7)).isoformat()


# --- candidate uploads, submit, send-back, re-upload, verify ----------------------------------------


def test_document_round_trip_send_back_one_mail_reupload_verify_then_closed(
    api, anon_api, hr_admin, company
):
    """I01 / I02: request -> upload per item (a renamed .exe refused, a second file over the limit
    refused) -> submit -> one item sent back (one mail listing it) -> re-upload -> submit -> verify
    all -> request verified; an upload after verification is refused."""
    with frozen_ist("01-12-2026 11:00"):
        p = _decided(company)
        ok(_request(api, hr_admin, company, p, dueDate="2026-12-08"), 201)
        doc_request = DocumentRequest.objects.get(application=p.application)
        items = _file_items(doc_request)
        assert len(items) >= 2, "the checklist has at least two file items"
        browser = _browser(anon_api, p)

        section = ok(browser.get(_docs(p)))
        assert section["state"] == "sent"
        assert_no_internal_fields(section)

        first, second, *rest = items
        assert_problem(
            _upload(browser, p, first, data=EXE, name="scan.pdf"), 400, "FILE_CONTENT_MISMATCH"
        )
        ok(_upload(browser, p, first), 201)
        assert_problem(_upload(browser, p, first, name="again.pdf"), 400, "FILE_TOO_MANY")
        for item in [second, *rest]:
            ok(_upload(browser, p, item), 201)
        ok(browser.post(f"{_docs(p)}/submit", {}, format="json"))

        ok(
            api(hr_admin).post(
                f"{base(company)}/document-submissions/{_submission(doc_request, first).pk}/verify",
                {},
                format="json",
            )
        )
        ok(
            api(hr_admin).post(
                f"{base(company)}/document-submissions/{_submission(doc_request, second).pk}/send-back",
                {"reason": "The scan is blurred."},
                format="json",
            )
        )
        ok(
            api(hr_admin).post(
                f"{base(company)}/document-requests/{doc_request.pk}/return", {}, format="json"
            )
        )
        resent = OutboundMessage.objects.filter(email_type="documents_reupload")
        assert resent.count() == 1, "one send-back mail"
        label = common.question_map(doc_request.snapshot)[second]["label"]
        assert label in resent.first().body_text, "the mail lists the item sent back"

        # maxFiles is 1: the candidate removes the blurred scan, then uploads the new one
        old = _submission(doc_request, second).documents.get()
        ok(
            browser.post(
                f"{_docs(p)}/items/{second}/remove-file", {"documentId": str(old.pk)}, format="json"
            )
        )
        ok(_upload(browser, p, second, name="rescan.pdf"), 201)
        ok(browser.post(f"{_docs(p)}/submit", {}, format="json"))
        for item in [second, *rest]:
            ok(
                api(hr_admin).post(
                    f"{base(company)}/document-submissions/{_submission(doc_request, item).pk}/verify",
                    {},
                    format="json",
                )
            )
        doc_request.refresh_from_db()
        assert doc_request.state == "verified"
        assert_problem(_upload(browser, p, first, name="late.pdf"), 409, "STATE_NOT_ALLOWED")


# --- reminder -----------------------------------------------------------------------------------------


def test_due_reminder_goes_two_days_before_at_ten_ist_once(api, hr_admin, company):
    """H08: a request due 05-12-2026 gets one reminder on 03-12-2026, the day the clock reads 10:00 IST."""
    with frozen_ist("01-12-2026 11:00"):
        p = _decided(company)
        ok(_request(api, hr_admin, company, p, dueDate="2026-12-05"), 201)

    def reminders():
        return OutboundMessage.objects.filter(
            email_type="documents_reminder", application_id=p.application.pk
        )

    with frozen_ist("03-12-2026 10:00"):
        send_due_reminders()
        first = reminders().count()
        send_due_reminders()
        second = reminders().count()
    assert first == 1
    assert second == first, "running again sends nothing new"


@pytest.mark.skip(
    reason="H11 DECISION_LOCKED needs U25 (interview day), which is not merged to main"
)
def test_h11_a_decision_change_after_the_request_is_locked(api, hr_admin, company):
    p = _decided(company)
    ok(_request(api, hr_admin, company, p), 201)
