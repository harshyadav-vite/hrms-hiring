"""What the candidate does on the status page: upload, answer, remove, submit (U22 C2)."""

import datetime as dt

import pytest
from django.utils import timezone

from apps.documents.models import DocumentSubmission
from apps.documents.tests.conftest import (
    BASE,
    JPG,
    PDF,
    PNG,
    make_docx,
    pdf_of,
    upload,
)
from core.models import Document, Event
from core.testing.asserts import assert_no_internal_fields, assert_problem

pytestmark = pytest.mark.django_db

MB = 1024 * 1024


def section(r):
    resp = r.client.get(f"{r.base}/documents")
    assert resp.status_code == 200, resp.content
    return resp.json()


def sub_of(r, item_id):
    return DocumentSubmission.objects.get(request=r.doc_request, item_id=item_id)


def set_state(r, item_id, state, **extra):
    DocumentSubmission.objects.filter(request=r.doc_request, item_id=item_id).update(
        state=state, **extra
    )


def fill_everything(r):
    assert upload(r.client, r.base, "qpancard", PDF, "pan.pdf").status_code == 201
    assert upload(r.client, r.base, "qdegree", PDF, "deg.pdf").status_code == 201
    resp = r.client.post(
        f"{r.base}/documents/items/qbirthdate/value", {"value": "1990-05-17"}, format="json"
    )
    assert resp.status_code == 200, resp.content


# --- the section and who may open it -------------------------------------------------------------


def test_section_payload_has_exactly_the_documented_members(requested):
    body = section(requested)
    assert set(body) == {
        "requestId",
        "state",
        "dueDate",
        "overdue",
        "canEdit",
        "canSubmit",
        "schema",
        "answers",
        "itemStatus",
    }
    assert body["state"] == "sent" and body["canEdit"] is True and body["canSubmit"] is False
    assert body["overdue"] is False
    assert body["itemStatus"]["qpancard"] == {"state": "waiting"}
    assert [q["id"] for q in body["schema"]["sections"][0]["items"]][0] == "qpancard"
    assert_no_internal_fields(body)


def test_wrong_token_is_404_and_no_device_cookie_is_otp_required(requested, anon_api):
    from rest_framework.test import APIClient

    assert (
        requested.client.get("/api/v1/public/applications/not-a-real-token/documents").status_code
        == 404
    )
    stranger = APIClient()  # a browser the candidate never verified
    resp = stranger.get(f"{requested.base}/documents")
    body = assert_problem(resp, 401, "OTP_REQUIRED")
    assert "maskedEmail" in body
    for path in ("documents/uploads", "documents/submit"):
        resp = stranger.post(
            f"{requested.base}/{path}",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"stranger-{path[-4:]}-key",
        )
        assert resp.status_code == 401, path


def test_no_request_or_a_cancelled_request_has_no_section(w, requested, api):
    resp = api(w.hr).post(
        f"{BASE}/document-requests/{requested.doc_request.pk}/cancel",
        {"reason": "Wrong list"},
        format="json",
    )
    assert resp.status_code == 200
    assert requested.client.get(f"{requested.base}/documents").status_code == 404
    from apps.documents import candidate_service

    assert candidate_service.section(w.app) is None


def test_the_status_host_section_provider_is_registered():
    from core.registries import status_sections

    assert "documents" in status_sections.names()
    assert [name for name, _ in status_sections.ordered()].index("documents") >= 0


# --- uploads: limits come from the item and the stored record -------------------------------------


def test_upload_makes_the_item_uploaded_and_reports_stored_facts(requested):
    resp = upload(requested.client, requested.base, "qpancard", PDF, "../../etc/PAN card.pdf")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["itemStatus"]["qpancard"] == {"state": "uploaded"}
    (file,) = body["answers"]["qpancard"]
    assert file["filename"] == "PAN card.pdf" and file["sizeBytes"] == len(PDF)
    assert set(file) == {"documentId", "filename", "sizeBytes"}
    stored = Document.objects.get(pk=file["documentId"])
    assert (
        stored.owner_type == "documents.submission"
        and stored.owner_id == sub_of(requested, "qpancard").pk
    )
    assert stored.company_id == requested.w.company.pk and stored.content_type == "application/pdf"
    assert_no_internal_fields(body)


def test_content_must_match_the_type_and_the_item_accept_list(requested):
    base, client = requested.base, requested.client
    # a PNG renamed to .pdf: sniffed content decides
    assert_problem(upload(client, base, "qpancard", PNG, "x.pdf"), 400, "FILE_CONTENT_MISMATCH")
    # a real PNG on an item that takes pdf only
    assert_problem(upload(client, base, "qdegree", PNG, "x.png"), 400, "FILE_TYPE_NOT_ALLOWED")
    # a real DOCX on a pdf/jpg item
    assert_problem(
        upload(client, base, "qpancard", make_docx(), "x.docx"), 400, "FILE_TYPE_NOT_ALLOWED"
    )
    assert_problem(upload(client, base, "qpancard", b"", "x.pdf"), 400, "FILE_EMPTY")
    assert upload(client, base, "qpancard", JPG, "x.jpg").status_code == 201
    assert Document.objects.filter(owner_type="documents.submission").count() == 1


def test_size_limit_is_the_items_own(requested):
    base, client = requested.base, requested.client
    assert_problem(
        upload(client, base, "qpancard", pdf_of(MB + 1), "big.pdf"), 413, "FILE_TOO_LARGE"
    )  # qpancard allows 1 MB
    assert upload(client, base, "qpancard", pdf_of(MB), "ok.pdf").status_code == 201
    assert upload(client, base, "qdegree", pdf_of(MB + 100), "deg.pdf").status_code == 201  # 2 MB


def test_count_limit_is_per_item_and_strict(requested):
    base, client = requested.base, requested.client
    assert upload(client, base, "qpancard", PDF, "a.pdf").status_code == 201
    assert_problem(upload(client, base, "qpancard", PDF, "b.pdf"), 400, "FILE_TOO_MANY")
    assert upload(client, base, "qdegree", PDF, "a.pdf").status_code == 201
    assert upload(client, base, "qdegree", PDF, "b.pdf").status_code == 201
    assert_problem(upload(client, base, "qdegree", PDF, "c.pdf"), 400, "FILE_TOO_MANY")
    assert sub_of(requested, "qdegree").documents.count() == 2


def test_upload_to_a_non_file_or_unknown_item_is_refused(requested):
    base, client = requested.base, requested.client
    assert upload(client, base, "qbirthdate", PDF, "x.pdf").status_code == 400
    assert upload(client, base, "qnothing", PDF, "x.pdf").status_code == 404
    assert Document.objects.filter(owner_type="documents.submission").count() == 0


def test_a_repeated_upload_stores_one_file_and_no_idempotency_record_holds_the_token(requested):
    from core.models import IdempotencyRecord

    first = upload(requested.client, requested.base, "qpancard", PDF, "a.pdf")
    again = upload(requested.client, requested.base, "qpancard", PDF, "a.pdf")
    assert first.status_code == 201
    assert_problem(again, 400, "FILE_TOO_MANY")
    assert Document.objects.filter(owner_type="documents.submission", status="active").count() == 1
    # the status token sits in the URL: it must never be kept in the idempotency store (AS-206)
    assert not IdempotencyRecord.objects.filter(path__contains=requested.token[:12]).exists()
    assert not IdempotencyRecord.objects.filter(path__contains="/public/applications/").exists()


def test_oversized_body_is_refused_before_reading(requested):
    resp = requested.client.post(
        f"{requested.base}/documents/uploads",
        b"x",
        content_type="multipart/form-data; boundary=x",
        CONTENT_LENGTH=str(12 * MB),
        HTTP_IDEMPOTENCY_KEY="big-body-0001",
    )
    assert resp.status_code == 413


# --- ownership -------------------------------------------------------------------------------------


def make_other_request(requested, api):
    """A second candidate with a request of their own, and one uploaded file."""
    from apps.applications.factories import ApplicationFactory
    from apps.documents.factories import DocumentRequestFactory
    from apps.interviews.factories import InterviewFactory

    w = requested.w
    other = ApplicationFactory(job_post=w.job, stage="documents", form_version=w.app.form_version)
    InterviewFactory(application=other, state="completed")
    other_req = DocumentRequestFactory(
        application=other, requested_by=w.hm, snapshot=w.p.checklist.schema
    )
    sub = DocumentSubmission.objects.create(request=other_req, item_id="qpancard")
    from core import storage

    doc = storage.put_file(
        data=PDF,
        filename="theirs.pdf",
        allowed={"pdf"},
        max_bytes=MB,
        owner_type="documents.submission",
        owner_id=sub.pk,
        company=w.company,
    )
    sub.documents.add(doc)
    return doc


def test_another_candidates_file_cannot_be_viewed_or_removed(requested, api):
    theirs = make_other_request(requested, api)
    base, client = requested.base, requested.client
    assert upload(client, base, "qpancard", PDF, "mine.pdf").status_code == 201
    resp = client.get(f"{base}/documents/files/{theirs.pk}")
    assert resp.status_code == 404
    resp = client.post(
        f"{base}/documents/items/qpancard/remove-file",
        {"documentId": str(theirs.pk)},
        format="json",
    )
    assert resp.status_code == 404
    assert (
        theirs.owner_id is not None
        and DocumentSubmission.objects.get(documents=theirs).documents.count() == 1
    )
    # a malformed id is a plain 404/400, never a 500
    assert (
        client.post(
            f"{base}/documents/items/qpancard/remove-file", {"documentId": "nope"}, format="json"
        ).status_code
        == 404
    )


def test_a_file_cannot_be_removed_through_another_item(requested):
    base, client = requested.base, requested.client
    body = upload(client, base, "qpancard", PDF, "mine.pdf").json()
    doc_id = body["answers"]["qpancard"][0]["documentId"]
    resp = client.post(
        f"{base}/documents/items/qdegree/remove-file", {"documentId": doc_id}, format="json"
    )
    assert resp.status_code == 404
    resp = client.post(
        f"{base}/documents/items/qpancard/remove-file", {"documentId": doc_id}, format="json"
    )
    assert resp.status_code == 200 and resp.json()["itemStatus"]["qpancard"] == {"state": "waiting"}
    assert Document.objects.filter(pk=doc_id).exists()  # nothing is deleted (soft delete)


def test_own_file_is_served_with_safe_headers_and_audited(requested):
    base, client = requested.base, requested.client
    pdf_id = upload(client, base, "qpancard", PDF, "pan.pdf").json()["answers"]["qpancard"][0][
        "documentId"
    ]
    resp = client.get(f"{base}/documents/files/{pdf_id}")
    assert resp.status_code == 200 and resp.content == PDF
    assert resp["Content-Disposition"].startswith("inline")
    assert resp["X-Content-Type-Options"] == "nosniff"
    assert Event.objects.filter(event_type="document.viewed", subject_id=pdf_id).count() == 1


# --- answers ----------------------------------------------------------------------------------------


def test_answers_are_validated_saved_and_clearable(requested):
    base, client = requested.base, requested.client
    url = f"{base}/documents/items/qbirthdate/value"
    bad = client.post(url, {"value": "not a date"}, format="json")
    assert bad.status_code == 400 and "qbirthdate" in bad.json()["fieldErrors"]
    ok = client.post(url, {"value": "1990-05-17"}, format="json")
    assert ok.status_code == 200
    body = ok.json()
    assert body["answers"]["qbirthdate"] == "1990-05-17"
    assert body["itemStatus"]["qbirthdate"] == {"state": "uploaded"}
    cleared = client.post(url, {"value": ""}, format="json").json()
    assert "qbirthdate" not in cleared["answers"]
    assert cleared["itemStatus"]["qbirthdate"] == {"state": "waiting"}
    # a file item takes no typed answer
    assert (
        client.post(
            f"{base}/documents/items/qpancard/value", {"value": "x"}, format="json"
        ).status_code
        == 400
    )


# --- submit ------------------------------------------------------------------------------------------


def test_submit_needs_every_required_item_with_errors_by_item_id(requested):
    base, client = requested.base, requested.client
    upload(client, base, "qpancard", PDF, "pan.pdf")
    resp = client.post(f"{base}/documents/submit", {}, format="json")
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert set(body["fieldErrors"]) == {"qdegree", "qbirthdate"}  # qnotice is optional
    requested.doc_request.refresh_from_db()
    assert requested.doc_request.state == "sent"


def test_submit_moves_to_submitted_notifies_the_hiring_manager_and_runs_once(requested):
    from apps.notifications.models import Notification

    fill_everything(requested)
    assert section(requested)["canSubmit"] is True
    key = {"HTTP_IDEMPOTENCY_KEY": "submit-key-0001"}
    resp = requested.client.post(f"{requested.base}/documents/submit", {}, format="json", **key)
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["state"] == "submitted" and body["canEdit"] is False and body["canSubmit"] is False
    assert_no_internal_fields(body)
    requested.doc_request.refresh_from_db()
    assert requested.doc_request.submitted_at is not None
    notes = Notification.objects.filter(type="documents.submitted")
    assert [n.user_id for n in notes] == [requested.w.hm.pk]
    assert "tab=documents" in notes[0].link
    # runs twice: a retry (even with the same key) is a state error and notifies nobody again
    replay = requested.client.post(f"{requested.base}/documents/submit", {}, format="json", **key)
    assert_problem(replay, 409, "STATE_NOT_ALLOWED")
    again = requested.client.post(f"{requested.base}/documents/submit", {}, format="json")
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert Notification.objects.filter(type="documents.submitted").count() == 1
    assert Event.objects.filter(event_type="documents.request.submitted").count() == 1


def test_submit_without_a_hiring_manager_notifies_the_verifiers(requested):
    from apps.notifications.models import Notification

    requested.w.job.hiring_manager = None
    requested.w.job.save()
    fill_everything(requested)
    assert (
        requested.client.post(f"{requested.base}/documents/submit", {}, format="json").status_code
        == 200
    )
    recipients = set(
        Notification.objects.filter(type="documents.submitted").values_list("user_id", flat=True)
    )
    assert requested.w.hr.pk in recipients and requested.w.recruiter.pk not in recipients


def test_after_submit_the_candidate_cannot_change_anything(requested):
    fill_everything(requested)
    requested.client.post(f"{requested.base}/documents/submit", {}, format="json")
    base, client = requested.base, requested.client
    assert_problem(upload(client, base, "qdegree", PDF), 409, "STATE_NOT_ALLOWED")
    assert_problem(
        client.post(f"{base}/documents/items/qnotice/value", {"value": "x"}, format="json"),
        409,
        "STATE_NOT_ALLOWED",
    )


# --- verified items are locked (I02), overdue is a flag --------------------------------------------


def test_a_verified_item_cannot_be_replaced_or_removed(requested):
    base, client = requested.base, requested.client
    doc_id = upload(client, base, "qpancard", PDF, "pan.pdf").json()["answers"]["qpancard"][0][
        "documentId"
    ]
    set_state(
        requested,
        "qpancard",
        "verified",
        verified_at=timezone.now(),
        verified_by=requested.w.hm,
    )
    assert_problem(
        client.post(
            f"{base}/documents/items/qpancard/remove-file", {"documentId": doc_id}, format="json"
        ),
        409,
        "STATE_NOT_ALLOWED",
    )
    assert_problem(upload(client, base, "qpancard", PDF, "new.pdf"), 409, "STATE_NOT_ALLOWED")
    assert sub_of(requested, "qpancard").documents.count() == 1
    # the other items stay open while the request is
    assert upload(client, base, "qdegree", PDF, "deg.pdf").status_code == 201


def test_a_verified_request_is_read_only_and_never_names_the_verifier(requested):
    fill_everything(requested)
    DocumentSubmission.objects.filter(request=requested.doc_request).update(
        state="verified", verified_at=timezone.now(), verified_by=requested.w.hm
    )
    type(requested.doc_request).objects.filter(pk=requested.doc_request.pk).update(
        state="verified", verified_at=timezone.now()
    )
    resp = requested.client.get(f"{requested.base}/documents")
    text = resp.content.decode()
    body = resp.json()
    assert body["state"] == "verified" and body["canEdit"] is False
    for secret in (requested.w.hm.email, requested.w.hm.full_name, "verifiedBy", "verified_by"):
        assert secret not in text
    assert_no_internal_fields(body)
    assert_problem(
        upload(requested.client, requested.base, "qnotice", PDF), 409, "STATE_NOT_ALLOWED"
    )


def test_overdue_is_a_flag_and_uploads_stay_open(requested):
    from apps.documents.models import DocumentRequest

    yesterday = timezone.now() - dt.timedelta(days=1)
    DocumentRequest.objects.filter(pk=requested.doc_request.pk).update(due_at=yesterday)
    body = section(requested)
    assert body["overdue"] is True and body["canEdit"] is True
    assert upload(requested.client, requested.base, "qpancard", PDF, "pan.pdf").status_code == 201
    DocumentRequest.objects.filter(pk=requested.doc_request.pk).update(
        due_at=timezone.now() + dt.timedelta(hours=3)
    )
    assert section(requested)["overdue"] is False


def test_a_needs_reupload_item_shows_its_reason_and_must_be_replaced_before_submit(requested):
    base, client = requested.base, requested.client
    fill_everything(requested)
    set_state(requested, "qpancard", "needs_reupload", reason="The scan is blurred")
    type(requested.doc_request).objects.filter(pk=requested.doc_request.pk).update(
        state="sent_back"
    )
    body = section(requested)
    assert body["state"] == "sent_back" and body["canEdit"] is True
    assert body["itemStatus"]["qpancard"] == {
        "state": "needs_reupload",
        "reason": "The scan is blurred",
    }
    assert body["canSubmit"] is False
    resp = client.post(f"{base}/documents/submit", {}, format="json")
    assert "qpancard" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    doc_id = body["answers"]["qpancard"][0]["documentId"]
    client.post(
        f"{base}/documents/items/qpancard/remove-file", {"documentId": doc_id}, format="json"
    )
    assert upload(client, base, "qpancard", JPG, "pan2.jpg").status_code == 201
    after = section(requested)
    assert after["itemStatus"]["qpancard"] == {"state": "uploaded"}  # the reason is gone
    assert client.post(f"{base}/documents/submit", {}, format="json").status_code == 200


# --- staff reach the files only through the audited core endpoints ---------------------------------


def test_staff_view_and_download_through_core_endpoints_with_events(requested, api):
    w = requested.w
    doc_id = upload(requested.client, requested.base, "qpancard", PDF, "pan.pdf").json()["answers"][
        "qpancard"
    ][0]["documentId"]
    for user in (w.hr, w.hm, w.recruiter, w.panel):
        resp = api(user).get(f"{BASE}/documents/{doc_id}/view")
        assert resp.status_code == 200, user.email
    assert (
        api(w.hm)
        .get(f"{BASE}/documents/{doc_id}/download")["Content-Disposition"]
        .startswith("attachment")
    )
    assert Event.objects.filter(event_type="document.viewed", subject_id=doc_id).count() == 4
    assert Event.objects.filter(event_type="document.downloaded", subject_id=doc_id).count() == 1


def test_files_are_hidden_from_other_companies_and_other_departments(
    requested, api, make_user, other_company
):
    from apps.requisitions.factories import DepartmentFactory, member

    doc_id = upload(requested.client, requested.base, "qpancard", PDF, "pan.pdf").json()["answers"][
        "qpancard"
    ][0]["documentId"]
    outsider = make_user(company=other_company, roles=["hr_admin"])
    assert api(outsider).get(f"{BASE}/documents/{doc_id}/view").status_code in (403, 404)
    other_dept = member(
        requested.w.company,
        ["hiring_manager"],
        departments=[DepartmentFactory(company=requested.w.company)],
    )
    assert api(other_dept).get(f"{BASE}/documents/{doc_id}/view").status_code == 403
    stranger_panel = member(requested.w.company, ["panel_member"])
    assert api(stranger_panel).get(f"{BASE}/documents/{doc_id}/view").status_code == 403
    assert Event.objects.filter(event_type="document.viewed", subject_id=doc_id).count() == 0


def test_submit_rechecks_type_and_size_from_the_stored_record(requested):
    fill_everything(requested)
    stored = sub_of(requested, "qpancard").documents.get()
    Document.objects.filter(pk=stored.pk).update(
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        size_bytes=5 * MB,
    )
    resp = requested.client.post(f"{requested.base}/documents/submit", {}, format="json")
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert set(body["fieldErrors"]) == {"qpancard"}
    requested.doc_request.refresh_from_db()
    assert requested.doc_request.state == "sent"


def test_an_inactive_company_does_not_offer_upload_or_submit(w, requested):
    """U61 (AS-281): canEdit and canSubmit follow what the server will accept."""
    assert section(requested)["canEdit"] is True
    w.app.company.__class__.objects.filter(pk=w.app.company_id).update(status="inactive")
    body = section(requested)
    assert body["canEdit"] is False and body["canSubmit"] is False
    resp = requested.client.post(f"{requested.base}/documents/submit", {}, format="json")
    assert_problem(resp, 409, "COMPANY_INACTIVE")
