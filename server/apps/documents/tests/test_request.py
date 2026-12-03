"""Requesting documents: the H06 gate, snapshot, one open request, email, bulk (U22 C1)."""

import datetime as dt

import pytest

from apps.applications.models import StageMove
from apps.documents import selectors
from apps.documents.models import DocumentChecklist, DocumentRequest, DocumentSubmission
from apps.documents.tests.conftest import (
    BASE,
    change_decision,
    interview_in_round,
    valid_checklist,
)
from core.models import Event
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def url(app, path=""):
    return f"{BASE}/applications/{app.pk}/{path}"


def request_documents(client, w, **body):
    body.setdefault("senderId", str(w.sender.pk))
    return client.post(url(w.app, "document-requests"), body, format="json")


def stage_of(app):
    app.refresh_from_db()
    return app.stage


# --- the gate (H06) ----------------------------------------------------------------------------


def test_eligibility_is_true_after_a_qualified_decision_in_the_last_round(w, api):
    resp = api(w.hm).get(url(w.app, "document-request/eligibility"))
    assert resp.status_code == 200 and resp.json() == {"eligible": True}


def test_no_decision_means_no_request(w, api):
    from apps.applications.factories import ApplicationFactory
    from apps.interviews.factories import InterviewFactory

    fresh = ApplicationFactory(job_post=w.job, stage="interview", form_version=w.app.form_version)
    InterviewFactory(application=fresh, state="completed")
    resp = api(w.hm).post(
        url(fresh, "document-requests"), {"senderId": str(w.sender.pk)}, format="json"
    )
    assert_problem(resp, 409, "GATE_NOT_MET")
    assert DocumentRequest.objects.count() == 0 and stage_of(fresh) == "interview"
    body = api(w.hm).get(url(fresh, "document-request/eligibility")).json()
    assert body["eligible"] is False and "decision" in body["reason"]


@pytest.mark.parametrize("decision", ["on_hold", "not_qualified"])
def test_a_latest_decision_that_is_not_qualified_blocks_the_request(w, api, decision):
    change_decision(w.decision, decision)
    assert_problem(request_documents(api(w.hm), w), 409, "GATE_NOT_MET")
    assert not DocumentRequest.objects.exists()


def test_qualified_only_in_an_earlier_round_is_not_enough(w, api):
    w.job.rounds = [{"no": 1, "name": "Round 1"}, {"no": 2, "name": "Final"}]
    w.job.save()
    interview_in_round(w.app, 2)  # round 2 happened but nobody decided it
    resp = request_documents(api(w.hm), w)
    assert_problem(resp, 409, "GATE_NOT_MET")
    assert "round 2" in resp.json()["detail"]


def test_qualified_in_the_last_of_two_rounds_is_enough(w, api):
    from decimal import Decimal

    from apps.interviews.factories import InterviewDecisionFactory

    w.job.rounds = [{"no": 1, "name": "Round 1"}, {"no": 2, "name": "Final"}]
    w.job.save()
    second = interview_in_round(w.app, 2)
    InterviewDecisionFactory(
        interview=second, decision="qualified", score=Decimal("9.0"), decided_by=w.panel
    )
    assert request_documents(api(w.hm), w).status_code == 201


def test_a_decision_changed_to_not_qualified_afterwards_closes_the_gate(w, api):
    assert api(w.hm).get(url(w.app, "document-request/eligibility")).json()["eligible"] is True
    change_decision(w.decision, "not_qualified")
    resp = request_documents(api(w.hm), w)
    assert_problem(resp, 409, "GATE_NOT_MET")


def test_the_stage_must_be_interview(w, api):
    from apps.applications.models import Application

    Application.objects.filter(pk=w.app.pk).update(stage="screening")
    assert_problem(request_documents(api(w.hm), w), 409, "GATE_NOT_MET")


# --- the request -------------------------------------------------------------------------------


def test_request_freezes_the_checklist_creates_items_moves_stage_and_emails(
    w, api, mail_outbox, freeze_ist
):
    freeze_ist("01-12-2026 11:00")
    resp = request_documents(api(w.hm), w)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["state"] == "sent" and body["dueDate"] == "2026-12-08"  # +7 days (I01)
    assert [i["itemId"] for i in body["items"]] == ["qpancard", "qdegree", "qbirthdate", "qnotice"]
    assert all(i["state"] == "waiting" for i in body["items"])
    doc_request = DocumentRequest.objects.get()
    assert doc_request.snapshot == w.p.checklist.schema
    assert doc_request.due_at.isoformat() == "2026-12-08T18:29:59+00:00"  # 23:59:59 IST
    assert DocumentSubmission.objects.filter(request=doc_request).count() == 4
    assert stage_of(w.app) == "documents"
    move = StageMove.objects.filter(application=w.app).latest("created_at")
    assert (move.from_stage, move.to_stage, move.source) == (
        "interview",
        "documents",
        "documents.request",
    )
    mail = mail_outbox.for_type("documents_requested")
    assert len(mail) == 1 and mail[0].to == [w.app.candidate.email]
    assert "08 Dec 2026" in mail[0].body_html
    assert "PAN card" in mail[0].body_html and "Date of birth" in mail[0].body_html
    assert mail[0].from_email == "hr@vdtc.co.in" or mail[0].sender_id == w.sender.pk
    assert "u22-token" in mail[0].body_html
    event = Event.objects.get(event_type="documents.request.created")
    assert event.payload["after"]["items"] == 4


def test_due_date_can_be_chosen_but_not_in_the_past(w, api, freeze_ist):
    freeze_ist("01-12-2026 11:00")
    resp = request_documents(api(w.hm), w, dueDate="2026-11-30")
    assert resp.status_code == 400 and "dueDate" in resp.json()["fieldErrors"]
    resp = request_documents(api(w.hm), w, dueDate="2026-12-20")
    assert resp.status_code == 201 and resp.json()["dueDate"] == "2026-12-20"


def test_dialog_schema_replaces_the_job_checklist_for_this_candidate(w, api):
    schema = valid_checklist()
    schema["sections"][0]["items"] = schema["sections"][0]["items"][:1]
    resp = request_documents(api(w.hm), w, schema=schema)
    assert resp.status_code == 201
    assert [i["itemId"] for i in resp.json()["items"]] == ["qpancard"]
    assert DocumentChecklist.objects.get(job_post=w.job).schema == w.p.checklist.schema


def test_a_broken_or_empty_dialog_schema_is_refused(w, api):
    bad = valid_checklist()
    bad["sections"][0]["items"][0]["type"] = "paragraph"
    assert request_documents(api(w.hm), w, schema=bad).status_code == 400
    empty = valid_checklist()
    empty["sections"][0]["items"] = []
    assert request_documents(api(w.hm), w, schema=empty).status_code == 400
    blank = valid_checklist()
    blank["sections"][0]["items"][0]["label"] = " "
    assert request_documents(api(w.hm), w, schema=blank).status_code == 400
    assert not DocumentRequest.objects.exists() and stage_of(w.app) == "interview"


def test_job_without_a_checklist_cannot_be_requested(w, api):
    DocumentChecklist.objects.all().delete()
    assert_problem(request_documents(api(w.hm), w), 400, "CHECKLIST_MISSING")


def test_snapshot_is_unaffected_by_a_later_checklist_edit(w, api):
    request_documents(api(w.hm), w)
    frozen = DocumentRequest.objects.get().snapshot
    edited = valid_checklist()
    edited["sections"][0]["items"][0]["label"] = "Permanent account number"
    edited["sections"][0]["items"] = edited["sections"][0]["items"][:1]
    resp = api(w.hm).put(
        f"{BASE}/jobs/{w.job.pk}/document-checklist", {"schema": edited}, format="json"
    )
    assert resp.status_code == 200
    doc_request = DocumentRequest.objects.get()
    assert doc_request.snapshot == frozen
    assert doc_request.submissions.count() == 4


def test_sender_must_be_a_company_sender_and_cc_a_company_domain(w, api, mail_outbox):
    from apps.companies.models import SenderAddress

    other = SenderAddress.objects.create(
        company=w.p.company, from_name="X", from_email="x@vdtc.co.in", status="inactive"
    )
    assert request_documents(api(w.hm), w, senderId=str(other.pk)).status_code == 400
    resp = request_documents(api(w.hm), w, cc=["boss@gmail.com"])
    assert_problem(resp, 400, "CC_DOMAIN_NOT_ALLOWED")
    assert not DocumentRequest.objects.exists() and len(mail_outbox) == 0
    assert stage_of(w.app) == "interview"  # nothing half done
    ok = request_documents(api(w.hm), w, cc=["boss@vdtc.co.in"])
    assert ok.status_code == 201 and mail_outbox.for_type("documents_requested")[0].cc == [
        "boss@vdtc.co.in"
    ]


# --- one open request (runs twice) -------------------------------------------------------------


def test_same_key_replays_and_a_new_key_is_refused_with_one_request(w, api, mail_outbox):
    client = api(w.hm)
    first = client.post(
        url(w.app, "document-requests"),
        {"senderId": str(w.sender.pk)},
        format="json",
        HTTP_IDEMPOTENCY_KEY="doc-req-0001",
    )
    again = client.post(
        url(w.app, "document-requests"),
        {"senderId": str(w.sender.pk)},
        format="json",
        HTTP_IDEMPOTENCY_KEY="doc-req-0001",
    )
    assert first.status_code == again.status_code == 201
    assert again["Idempotent-Replay"] == "true"
    second = request_documents(client, w)  # a new key
    assert_problem(second, 409, "GATE_NOT_MET")
    assert DocumentRequest.objects.count() == 1
    assert len(mail_outbox.for_type("documents_requested")) == 1


def test_the_database_allows_one_open_request_per_application(w):
    from django.db import IntegrityError, transaction

    from apps.documents.factories import DocumentRequestFactory

    DocumentRequestFactory(application=w.app, requested_by=w.hm)
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentRequestFactory(application=w.app, requested_by=w.hm)
    DocumentRequestFactory(
        application=w.app,
        requested_by=w.hm,
        state="cancelled",
        cancelled_at=dt.datetime.now(dt.UTC),
        cancel_reason="x",
    )


def test_a_cancelled_request_allows_a_new_one(w, api):
    client = api(w.hm)
    request_documents(client, w)
    first = DocumentRequest.objects.get()
    resp = api(w.hr).post(
        f"{BASE}/document-requests/{first.pk}/cancel", {"reason": "Wrong list"}, format="json"
    )
    assert resp.status_code == 200 and stage_of(w.app) == "interview"
    assert request_documents(client, w).status_code == 201
    assert DocumentRequest.objects.count() == 2
    assert selectors.open_request(w.app.pk).pk != first.pk


# --- cancel (H11) ------------------------------------------------------------------------------


def test_cancel_moves_the_stage_back_logs_it_and_runs_once(w, api):
    request_documents(api(w.hm), w)
    doc_request = DocumentRequest.objects.get()
    resp = api(w.hr).post(
        f"{BASE}/document-requests/{doc_request.pk}/cancel",
        {"reason": "Candidate withdrew"},
        format="json",
    )
    assert resp.status_code == 200 and resp.json()["state"] == "cancelled"
    doc_request.refresh_from_db()
    assert doc_request.cancel_reason == "Candidate withdrew" and doc_request.cancelled_by == w.hr
    move = StageMove.objects.filter(application=w.app).latest("created_at")
    assert (move.to_stage, move.source) == ("interview", "documents.cancel")
    event = Event.objects.get(event_type="documents.request.cancelled")
    assert event.payload["before"] == {"state": "sent"}
    assert selectors.open_request(w.app.pk) is None
    again = api(w.hr).post(
        f"{BASE}/document-requests/{doc_request.pk}/cancel", {"reason": "x"}, format="json"
    )
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert StageMove.objects.filter(application=w.app, source="documents.cancel").count() == 1


def test_cancel_needs_a_reason_and_hr_admin(w, api):
    request_documents(api(w.hm), w)
    doc_request = DocumentRequest.objects.get()
    path = f"{BASE}/document-requests/{doc_request.pk}/cancel"
    assert api(w.hr).post(path, {"reason": "  "}, format="json").status_code == 400
    assert api(w.hm).post(path, {"reason": "x"}, format="json").status_code == 403
    assert api(w.recruiter).post(path, {"reason": "x"}, format="json").status_code == 403
    doc_request.refresh_from_db()
    assert doc_request.state == "sent"


# --- selectors U25 and U27 use -----------------------------------------------------------------


def test_open_request_and_request_is_verified(w):
    from apps.documents.factories import DocumentRequestFactory

    assert selectors.open_request(w.app.pk) is None and not selectors.request_is_verified(w.app.pk)
    req = DocumentRequestFactory(application=w.app, requested_by=w.hm)
    assert selectors.open_request(w.app.pk) == req and not selectors.request_is_verified(w.app.pk)
    DocumentRequest.objects.filter(pk=req.pk).update(
        state="verified", verified_at=dt.datetime.now(dt.UTC)
    )
    assert selectors.open_request(w.app.pk) is None and selectors.request_is_verified(w.app.pk)


# --- bulk --------------------------------------------------------------------------------------


def test_bulk_request_reports_each_row(w, api, mail_outbox):
    from apps.applications.factories import ApplicationFactory
    from apps.interviews.factories import InterviewDecisionFactory, InterviewFactory

    other = ApplicationFactory(job_post=w.job, stage="interview", form_version=w.app.form_version)
    interview = InterviewFactory(application=other, state="completed")
    InterviewDecisionFactory(interview=interview, decision="on_hold", decided_by=w.panel)
    third = ApplicationFactory(job_post=w.job, stage="interview", form_version=w.app.form_version)
    interview3 = InterviewFactory(application=third, state="completed")
    InterviewDecisionFactory(interview=interview3, decision="qualified", decided_by=w.panel)
    ids = [str(w.app.pk), str(other.pk), str(third.pk)]
    resp = api(w.hm).post(
        f"{BASE}/applications/document-requests/bulk",
        {"ids": ids, "senderId": str(w.sender.pk), "dueDate": "2026-12-30"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert (body["succeeded"], body["failed"]) == (2, 1)
    by_id = {r["id"]: r for r in body["results"]}
    assert by_id[str(other.pk)]["code"] == "GATE_NOT_MET"
    assert len(mail_outbox.for_type("documents_requested")) == 2
    assert set(DocumentRequest.objects.values_list("application_id", flat=True)) == {
        w.app.pk,
        third.pk,
    }
    again = (
        api(w.hm)
        .post(f"{BASE}/applications/document-requests/bulk", {"ids": ids}, format="json")
        .json()
    )
    assert (again["succeeded"], again["failed"]) == (0, 3)
    assert DocumentRequest.objects.count() == 2


# --- permissions -------------------------------------------------------------------------------


def test_request_permission_matrix(w, api):
    path = url(w.app, "document-requests")
    assert_permission_matrix(
        path,
        "POST",
        allowed=[w.hr, w.hm],
        denied=[w.recruiter, w.panel],
        data_factory=lambda user: {"senderId": str(w.sender.pk), "dueDate": "2020-01-01"},
    )
    assert_permission_matrix(
        url(w.app, "document-request/eligibility"),
        "GET",
        allowed=[w.hr, w.hm],
        denied=[w.recruiter, w.panel],
    )


def test_other_company_and_other_department_get_not_found(w, api, other_company, make_user):
    from apps.requisitions.factories import DepartmentFactory, member

    outsider = make_user(company=other_company, roles=["hr_admin"])
    assert_other_company_denied(api(outsider), "POST", url(w.app, "document-requests"), {})
    assert_other_company_denied(api(outsider), "GET", url(w.app, "document-request"))
    other_dept_hm = member(
        w.company, ["hiring_manager"], departments=[DepartmentFactory(company=w.company)]
    )
    resp = request_documents(api(other_dept_hm), w)
    assert resp.status_code == 404 and not DocumentRequest.objects.exists()


def test_current_request_is_visible_to_view_holders_and_the_panel_only(w, api):
    request_documents(api(w.hm), w)
    path = url(w.app, "document-request")
    for user in (w.hr, w.recruiter, w.hm, w.panel):
        resp = api(user).get(path)
        assert resp.status_code == 200, user.email
        assert resp.json()["request"]["state"] == "sent"
    from apps.requisitions.factories import member

    stranger_panel = member(w.company, ["panel_member"])
    assert api(stranger_panel).get(path).status_code == 403
    w.job.panel.add(stranger_panel)  # a seat on the job: applications with a live interview
    assert api(stranger_panel).get(path).status_code == 200
    from apps.applications.factories import ApplicationFactory

    no_interview = ApplicationFactory(job_post=w.job, form_version=w.app.form_version)
    resp = api(stranger_panel).get(url(no_interview, "document-request"))
    assert resp.status_code == 404
