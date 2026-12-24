"""The interview packet (U25 C2, H13)."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from apps.applications.factories import AnswerFactory, ApplicationFactory
from apps.applications.models import Answer
from apps.assessments.factories import AssessmentFactory, AssessmentResultFactory
from apps.documents.factories import DocumentRequestFactory
from apps.forms.factories import application_schema, ensure_form_version
from apps.interviews.factories import InterviewDecisionFactory, InterviewFactory
from apps.interviews.tests.conftest import BASE, soon
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import member
from core.models import Event
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

SECRET_SALARY = "1850000"

EXTRA = [
    {"id": "qexp", "type": "experience", "label": "Experience", "pii": "pii"},
    {"id": "qcomp", "type": "compensation", "label": "Expected CTC", "pii": "sensitive_pii"},
    {"id": "qnote", "type": "short_text", "label": "Why this role", "pii": "none"},
]


@pytest.fixture
def pk(w):
    """An application with answers (experience, a sensitive CTC), a resume, a test score and an
    interview, on job ``w.job``."""
    version = ensure_form_version(
        JobPostFactory(company=w.company, state="published", requisition__department=w.d1),
        schema=application_schema(EXTRA),
    )
    app = ApplicationFactory(job_post=w.job, stage="interview", form_version=version)
    doc_id = str(uuid.uuid4())
    AnswerFactory(
        application=app,
        question_id="qresume",
        value=[{"documentId": doc_id, "filename": "cv.pdf", "sizeBytes": 1200}],
    )
    AnswerFactory(application=app, question_id="qnote", value="I like audit work")
    AnswerFactory(
        application=app,
        question_id="qexp",
        value=[
            {"company": "Old Co", "role": "Trainee", "from": "2018-01-01", "to": "2020-01-01"},
            {
                "company": "Acme LLP",
                "role": "Associate",
                "from": "2020-02-01",
                "to": None,
                "current": True,
            },
        ],
    )
    sensitive = Answer(application=app, question_id="qcomp")
    sensitive.set_value({"amount": int(SECRET_SALARY)}, sensitive=True)
    sensitive.save()
    interview = InterviewFactory(application=app, starts_at=soon(5))
    result = AssessmentResultFactory(
        application=app,
        assessment=AssessmentFactory(
            job_post=w.job, max_marks=Decimal("50.0"), pass_marks=Decimal("20.0")
        ),
        marks=Decimal("32.5"),
        set_label="Set B",
        remark="Neat paper",
    )
    return type("P", (), {"app": app, "iv": interview, "doc_id": doc_id, "result": result})()


def get(client, pk, by="application"):
    if by == "application":
        return client.get(f"{BASE}/applications/{pk.app.pk}/packet")
    return client.get(f"{BASE}/interviews/{pk.iv.pk}/packet")


def test_recruiter_packet_has_summary_score_answers_and_resume(w, api, pk):
    resp = get(api(w.rec), pk)
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert resp["Cache-Control"] == "private, no-store"
    summary = body["summary"]
    assert summary["number"] == pk.app.number and summary["jobTitle"] == w.job.title
    assert summary["currentEmployer"] == "Acme LLP"
    assert summary["experience"]["years"] >= 4
    assert summary["contactMasked"] is True and "****" in summary["email"]
    assert (
        body["interview"]["id"] == str(pk.iv.pk) and body["interview"]["roundName"] == "Technical"
    )
    assert body["testScore"]["marks"] == 32.5 and body["testScore"]["maxMarks"] == 50.0
    assert body["testScore"]["passMarks"] == 20.0 and body["testScore"]["passed"] is True
    assert body["testScore"]["setLabel"] == "Set B"
    assert body["resume"]["documentId"] == pk.doc_id
    assert body["form"]["answers"]["qnote"] == "I like audit work"
    assert body["form"]["sensitiveQuestionIds"] == ["qcomp"]
    assert "qcomp" not in body["form"]["answers"]
    assert body["form"]["canUnmask"] is False
    assert body["canDecide"] is False and body["scoreMax"] == 10.0
    assert body["decisions"] == [] and body["salaryForwarded"] is None


def test_the_salary_answer_and_the_answer_key_are_never_in_the_packet(w, api, pk):
    for user in (w.hr, w.rec, w.hm, w.panel_user):
        text = get(api(user), pk).content.decode()
        assert SECRET_SALARY not in text
        assert "answerKey" not in text and "answer_key" not in text


def test_hr_admin_sees_contact_unmasked_and_can_unmask_through_the_audited_call(w, api, pk):
    body = get(api(w.hr), pk).json()
    assert body["summary"]["contactMasked"] is False
    assert body["summary"]["email"] == pk.app.candidate.email
    assert body["form"]["canUnmask"] is True
    assert Event.objects.filter(event_type="pii.contact_viewed", subject_id=pk.app.pk).exists()


def test_by_interview_and_by_application_agree(w, api, pk):
    a = get(api(w.rec), pk).json()
    b = get(api(w.rec), pk, by="interview").json()
    assert a["interview"] == b["interview"] and a["summary"] == b["summary"]


def test_no_test_score_is_null(w, api):
    app = ApplicationFactory(job_post=w.job, stage="interview")
    InterviewFactory(application=app, starts_at=soon(5))
    assert api(w.rec).get(f"{BASE}/applications/{app.pk}/packet").json()["testScore"] is None


def test_panel_member_can_decide_and_others_cannot(w, api, pk):
    assert get(api(w.panel_user), pk).json()["canDecide"] is True
    assert get(api(w.hm), pk).json()["canDecide"] is False
    assert get(api(w.hr), pk).json()["canDecide"] is False
    assert get(api(w.rec), pk).json()["canDecide"] is False


def test_documents_request_locks_the_decision_in_the_packet(w, api, pk):
    DocumentRequestFactory(application=pk.app, state="sent")
    body = get(api(w.panel_user), pk).json()
    assert body["canDecide"] is False and "locked" in body["decideBlockedReason"]
    # a cancelled request does not lock
    pk.app.document_requests.all().delete()
    DocumentRequestFactory(application=pk.app, state="cancelled")
    assert get(api(w.panel_user), pk).json()["canDecide"] is True


def test_packet_lists_the_decision_history(w, api, pk):
    InterviewDecisionFactory(interview=pk.iv, decided_by=w.panel_user, note="Team-only note")
    body = get(api(w.hm), pk).json()
    [entry] = body["decisions"]
    assert entry["decision"] == "qualified" and entry["score"] == 7.5 and entry["isLatest"] is True
    assert entry["decidedBy"]["name"] == w.panel_user.full_name


def test_packet_permissions(w, api, pk, outsider):
    url = f"{BASE}/applications/{pk.app.pk}/packet"
    assert_permission_matrix(
        url, "get", allowed=[w.hr, w.rec, w.hm, w.panel_user], denied=[w.nobody]
    )
    assert_other_company_denied(api(outsider), "get", url)
    assert_other_company_denied(api(outsider), "get", f"{BASE}/interviews/{pk.iv.pk}/packet")


def test_a_panel_member_of_another_job_gets_404(w, api, pk):
    stranger = member(w.company, ["panel_member"])
    w.j2.panel.add(stranger)
    assert_problem(get(api(stranger), pk), 404, "NOT_FOUND")
    assert_problem(get(api(stranger), pk, by="interview"), 404, "NOT_FOUND")


def test_a_hiring_manager_of_another_department_gets_404(w, api):
    app = ApplicationFactory(job_post=w.j2, stage="interview")
    InterviewFactory(application=app, starts_at=soon(5))
    assert_problem(api(w.hm).get(f"{BASE}/applications/{app.pk}/packet"), 404, "NOT_FOUND")


def test_panel_cannot_open_an_application_without_a_live_interview(w, api):
    app = ApplicationFactory(job_post=w.job, stage="shortlisted")
    assert_problem(api(w.panel_user).get(f"{BASE}/applications/{app.pk}/packet"), 404, "NOT_FOUND")
    assert api(w.rec).get(f"{BASE}/applications/{app.pk}/packet").json()["interview"] is None


# --- U64: what the packet needs to enter the written-test marks ------------------------------


def test_packet_says_who_may_score_and_what_the_test_set_allows(w, api, pk):
    from apps.assessments.factories import AssessmentFileFactory

    AssessmentFileFactory(assessment=pk.result.assessment, label="Set A")
    scorer = get(api(w.hm), pk).json()
    assert scorer["canScore"] is True
    assert scorer["testSet"] == {
        "hasTestSet": True,
        "maxMarks": 50.0,
        "passMarks": 20.0,
        "setLabels": ["Set A"],
    }
    # The recruiter holds no assessments.score: no score button, and no paper labels either.
    reader = get(api(w.rec), pk).json()
    assert reader["canScore"] is False
    assert reader["testSet"]["hasTestSet"] is True and reader["testSet"]["setLabels"] == []
    assert get(api(w.panel_user), pk).json()["canScore"] is False


def test_a_job_without_a_test_set_has_no_test_set_in_the_packet(w, api):
    app = ApplicationFactory(job_post=w.job, stage="interview")
    InterviewFactory(application=app, starts_at=soon(5))
    body = api(w.hm).get(f"{BASE}/applications/{app.pk}/packet").json()
    assert body["testSet"] == {
        "hasTestSet": False,
        "maxMarks": None,
        "passMarks": None,
        "setLabels": [],
    }
    assert body["canScore"] is True  # the key is held; the client hides entry without a test set


def test_another_companys_packet_is_still_404_with_the_new_fields(w, api, outsider, pk):
    assert_other_company_denied(api(outsider), "get", f"{BASE}/interviews/{pk.iv.pk}/packet")
