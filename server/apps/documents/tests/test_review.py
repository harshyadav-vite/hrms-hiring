"""Staff review: verify, needs re-upload, send back, lock after verification, cancel (U22 C3)."""

import pytest

from apps.documents import selectors
from apps.documents.models import DocumentRequest, DocumentSubmission
from apps.documents.tests.conftest import BASE, JPG, PDF, upload
from apps.documents.tests.test_candidate import fill_everything, section, sub_of
from core.models import Event
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def submitted(requested):
    """The candidate has filled everything and submitted."""
    fill_everything(requested)
    resp = requested.client.post(f"{requested.base}/documents/submit", {}, format="json")
    assert resp.status_code == 200, resp.content
    requested.doc_request.refresh_from_db()
    return requested


def verify(client, r, item_id):
    return client.post(
        f"{BASE}/document-submissions/{sub_of(r, item_id).pk}/verify", {}, format="json"
    )


def send_back(client, r, item_id, reason="The scan is blurred"):
    return client.post(
        f"{BASE}/document-submissions/{sub_of(r, item_id).pk}/send-back",
        {"reason": reason},
        format="json",
    )


def return_request(client, r, **body):
    body.setdefault("senderId", str(r.w.sender.pk))
    return client.post(f"{BASE}/document-requests/{r.doc_request.pk}/return", body, format="json")


def state_of(r):
    r.doc_request.refresh_from_db()
    return r.doc_request.state


# --- the staff view ----------------------------------------------------------------------------


def test_staff_view_lists_items_files_and_names_the_verifier(submitted, api):
    w = submitted.w
    verify(api(w.hm), submitted, "qpancard")
    resp = api(w.hr).get(f"{BASE}/applications/{w.app.pk}/document-request")
    body = resp.json()["request"]
    assert body["state"] == "submitted" and body["requestedBy"]
    items = {i["itemId"]: i for i in body["items"]}
    assert (
        items["qpancard"]["state"] == "verified"
        and items["qpancard"]["verifiedBy"] == w.hm.full_name
    )
    pan_file = items["qpancard"]["files"][0]
    assert set(pan_file) == {"documentId", "filename", "contentType", "sizeBytes"}
    assert items["qbirthdate"]["answer"] == "1990-05-17"


# --- verify ----------------------------------------------------------------------------------------


def test_verify_marks_the_item_logs_before_and_after_and_runs_once(submitted, api):
    w = submitted.w
    resp = verify(api(w.hm), submitted, "qpancard")
    assert resp.status_code == 200
    sub = sub_of(submitted, "qpancard")
    assert sub.state == "verified" and sub.verified_by == w.hm and sub.verified_at is not None
    event = Event.objects.get(event_type="documents.item.verified")
    assert event.payload["before"] == {"state": "uploaded"}
    assert event.payload["after"] == {"state": "verified"}
    assert state_of(submitted) == "submitted"  # others are still unchecked
    again = verify(api(w.hm), submitted, "qpancard")
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert Event.objects.filter(event_type="documents.item.verified").count() == 1


def test_nothing_is_reviewed_before_the_candidate_submits(requested, api):
    fill = upload(requested.client, requested.base, "qpancard", PDF, "pan.pdf")
    assert fill.status_code == 201
    assert_problem(verify(api(requested.w.hm), requested, "qpancard"), 409, "STATE_NOT_ALLOWED")
    assert_problem(send_back(api(requested.w.hm), requested, "qpancard"), 409, "STATE_NOT_ALLOWED")
    assert sub_of(requested, "qpancard").state == "uploaded"


def test_a_waiting_item_cannot_be_verified(submitted, api):
    # qnotice (optional) was never supplied, so it is still waiting
    assert sub_of(submitted, "qnotice").state == "waiting"
    assert_problem(verify(api(submitted.w.hm), submitted, "qnotice"), 409, "STATE_NOT_ALLOWED")


def test_request_is_verified_when_every_required_item_is_verified(submitted, api):
    w = submitted.w
    client = api(w.hm)
    assert not selectors.request_is_verified(w.app.pk)
    for item in ("qpancard", "qdegree"):
        verify(client, submitted, item)
    assert state_of(submitted) == "submitted"
    verify(client, submitted, "qbirthdate")  # qnotice is optional and not needed
    assert state_of(submitted) == "verified"
    assert submitted.doc_request.verified_at is not None
    assert selectors.request_is_verified(w.app.pk) and selectors.open_request(w.app.pk) is None
    assert Event.objects.filter(event_type="documents.request.verified").count() == 1
    # the set is locked for the candidate (I02)
    body = section(submitted)
    assert body["state"] == "verified" and body["canEdit"] is False
    assert_problem(
        upload(submitted.client, submitted.base, "qnotice", PDF), 409, "STATE_NOT_ALLOWED"
    )
    # a verified request cannot be cancelled, only an open one
    assert_problem(
        api(w.hr).post(
            f"{BASE}/document-requests/{submitted.doc_request.pk}/cancel",
            {"reason": "x"},
            format="json",
        ),
        409,
        "STATE_NOT_ALLOWED",
    )


# --- needs re-upload and send back ---------------------------------------------------------------


def test_send_back_needs_a_reason_and_sends_no_email_yet(submitted, api, mail_outbox):
    client = api(submitted.w.hm)
    assert send_back(client, submitted, "qpancard", reason="  ").status_code == 400
    assert send_back(client, submitted, "qpancard", reason="x" * 2001).status_code == 400
    ok = send_back(client, submitted, "qpancard", reason="The scan is blurred")
    assert ok.status_code == 200
    sub = sub_of(submitted, "qpancard")
    assert sub.state == "needs_reupload" and sub.reason == "The scan is blurred"
    assert len(mail_outbox.for_type("documents_reupload")) == 0
    assert state_of(submitted) == "submitted"
    event = Event.objects.get(event_type="documents.item.needs_reupload")
    assert event.payload["reason"] == "The scan is blurred"
    again = send_back(client, submitted, "qpancard")  # runs twice
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert Event.objects.filter(event_type="documents.item.needs_reupload").count() == 1


def test_return_sends_one_email_listing_every_item_and_runs_once(submitted, api, mail_outbox):
    client = api(submitted.w.hm)
    verify(client, submitted, "qbirthdate")
    send_back(client, submitted, "qpancard", reason="The scan is blurred")
    send_back(client, submitted, "qdegree", reason="Page 2 is missing")
    resp = return_request(client, submitted, cc=["boss@vdtc.co.in"])
    assert resp.status_code == 200 and resp.json()["state"] == "sent_back"
    mail = mail_outbox.for_type("documents_reupload")
    assert len(mail) == 1 and mail[0].to == [submitted.w.app.candidate.email]
    assert mail[0].cc == ["boss@vdtc.co.in"]
    for text in ("PAN card", "The scan is blurred", "Degree certificate", "Page 2 is missing"):
        assert text in mail[0].body_html
    assert "Date of birth" not in mail[0].body_html  # verified items are not listed
    assert "u22-token" in mail[0].body_html  # the status link (U20 helper, patched in tests)
    assert Event.objects.filter(event_type="documents.request.sent_back").count() == 1
    again = return_request(client, submitted)
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert len(mail_outbox.for_type("documents_reupload")) == 1


def test_return_needs_at_least_one_item_to_fix(submitted, api, mail_outbox):
    assert_problem(return_request(api(submitted.w.hm), submitted), 409, "STATE_NOT_ALLOWED")
    assert len(mail_outbox.for_type("documents_reupload")) == 0
    assert state_of(submitted) == "submitted"


def test_return_sender_must_be_a_company_sender(submitted, api):
    send_back(api(submitted.w.hm), submitted, "qpancard")
    resp = return_request(
        api(submitted.w.hm), submitted, senderId="00000000-0000-4000-8000-000000000001"
    )
    assert resp.status_code == 400
    assert state_of(submitted) == "submitted"


def test_the_full_round_trip_back_to_verified(submitted, api, mail_outbox):
    w = submitted.w
    client = api(w.hm)
    verify(client, submitted, "qbirthdate")
    verify(client, submitted, "qdegree")
    send_back(client, submitted, "qpancard", reason="The scan is blurred")
    return_request(client, submitted)
    # the candidate replaces the flagged file and submits again
    body = section(submitted)
    assert body["state"] == "sent_back" and body["canEdit"] is True
    assert body["itemStatus"]["qpancard"]["reason"] == "The scan is blurred"
    assert body["itemStatus"]["qdegree"] == {"state": "verified"}
    old = body["answers"]["qpancard"][0]["documentId"]
    submitted.client.post(
        f"{submitted.base}/documents/items/qpancard/remove-file", {"documentId": old}, format="json"
    )
    assert upload(submitted.client, submitted.base, "qpancard", JPG, "pan2.jpg").status_code == 201
    resubmit = submitted.client.post(f"{submitted.base}/documents/submit", {}, format="json")
    assert resubmit.status_code == 200 and resubmit.json()["state"] == "submitted"
    verify(client, submitted, "qpancard")
    assert state_of(submitted) == "verified"
    assert len(mail_outbox.for_type("documents_reupload")) == 1


def test_review_is_closed_while_the_request_is_with_the_candidate(submitted, api):
    client = api(submitted.w.hm)
    send_back(client, submitted, "qpancard")
    return_request(client, submitted)
    assert state_of(submitted) == "sent_back"
    assert_problem(verify(client, submitted, "qdegree"), 409, "STATE_NOT_ALLOWED")
    assert_problem(send_back(client, submitted, "qdegree"), 409, "STATE_NOT_ALLOWED")


# --- cancel after submission ---------------------------------------------------------------------------


def test_cancel_after_submit_keeps_the_files_and_unlocks_the_decision(submitted, api):
    from apps.applications.models import Application
    from core.models import Document

    w = submitted.w
    before = Document.objects.filter(owner_type="documents.submission").count()
    resp = api(w.hr).post(
        f"{BASE}/document-requests/{submitted.doc_request.pk}/cancel",
        {"reason": "Candidate asked to restart"},
        format="json",
    )
    assert resp.status_code == 200 and state_of(submitted) == "cancelled"
    assert Application.objects.get(pk=w.app.pk).stage == "interview"
    assert Document.objects.filter(owner_type="documents.submission").count() == before
    assert not selectors.request_is_verified(w.app.pk)
    # the candidate no longer sees a documents section
    assert submitted.client.get(f"{submitted.base}/documents").status_code == 404
    # staff on the applicant still read the (cancelled-less) current request as empty
    cur = api(w.hr).get(f"{BASE}/applications/{w.app.pk}/document-request").json()
    assert cur == {"request": None}


# --- permissions ---------------------------------------------------------------------------------------


def test_verify_and_return_permission_matrix(submitted, api):
    r, w = submitted, submitted.w
    sub_path = f"{BASE}/document-submissions/{sub_of(r, 'qpancard').pk}/verify"
    assert_permission_matrix(
        sub_path,
        "POST",
        allowed=[w.hr, w.hm],
        denied=[w.recruiter, w.panel],
        data_factory=lambda user: {},
    )
    send_path = f"{BASE}/document-submissions/{sub_of(r, 'qdegree').pk}/send-back"
    assert_permission_matrix(
        send_path,
        "POST",
        allowed=[w.hr, w.hm],
        denied=[w.recruiter, w.panel],
        data_factory=lambda user: {"reason": "r"},
    )
    return_path = f"{BASE}/document-requests/{r.doc_request.pk}/return"
    assert_permission_matrix(
        return_path,
        "POST",
        allowed=[w.hr, w.hm],
        denied=[w.recruiter, w.panel],
        data_factory=lambda user: {"senderId": str(w.sender.pk)},
    )


def test_other_company_and_other_department_get_not_found(submitted, api, make_user, other_company):
    from apps.requisitions.factories import DepartmentFactory, member

    r, w = submitted, submitted.w
    outsider = make_user(company=other_company, roles=["hr_admin"])
    for path, body in (
        (f"{BASE}/document-submissions/{sub_of(r, 'qpancard').pk}/verify", {}),
        (f"{BASE}/document-submissions/{sub_of(r, 'qpancard').pk}/send-back", {"reason": "x"}),
        (f"{BASE}/document-requests/{r.doc_request.pk}/return", {}),
        (f"{BASE}/document-requests/{r.doc_request.pk}/cancel", {"reason": "x"}),
    ):
        assert_other_company_denied(api(outsider), "POST", path, body)
    other_dept_hm = member(
        w.company, ["hiring_manager"], departments=[DepartmentFactory(company=w.company)]
    )
    resp = verify(api(other_dept_hm), r, "qpancard")
    assert resp.status_code == 404
    assert return_request(api(other_dept_hm), r).status_code == 404
    assert sub_of(r, "qpancard").state == "uploaded"
    assert DocumentSubmission.objects.filter(request=r.doc_request, state="verified").count() == 0
    assert DocumentRequest.objects.get(pk=r.doc_request.pk).state == "submitted"


def test_send_back_event_records_reason_source(submitted, api):
    from apps.masters.models import ReasonOption

    ReasonOption.objects.create(
        company=submitted.w.app.company, category="document_reupload", label="Scan is blurred"
    )
    client = api(submitted.w.hm)
    assert send_back(client, submitted, "qpancard", reason="Scan is blurred").status_code == 200
    event = Event.objects.get(event_type="documents.item.needs_reupload")
    assert event.payload["reason_source"] == "list"


def test_send_back_collapses_inner_whitespace_so_the_source_matches(submitted, api):
    from apps.masters.models import ReasonOption

    ReasonOption.objects.create(
        company=submitted.w.app.company, category="document_reupload", label="Scan is blurred"
    )
    client = api(submitted.w.hm)
    assert (
        send_back(client, submitted, "qpancard", reason="  Scan  is\n blurred ").status_code == 200
    )
    assert sub_of(submitted, "qpancard").reason == "Scan is blurred"
    event = Event.objects.get(event_type="documents.item.needs_reupload")
    assert event.payload["reason"] == "Scan is blurred"
    assert event.payload["reason_source"] == "list"
