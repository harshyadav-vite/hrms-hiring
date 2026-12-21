"""Test-set API: access, validation, files, versioning, readiness, clone, document access."""

from __future__ import annotations

import io
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from pypdf import PdfWriter

from apps.applications.factories import ApplicationFactory
from apps.assessments import services
from apps.assessments.factories import AssessmentResultFactory
from apps.assessments.models import Assessment, AssessmentFile
from apps.jobs.factories import build_scoping_world
from core import registries
from core.models import Event
from core.testing.asserts import assert_event, assert_other_company_denied, assert_problem

pytestmark = pytest.mark.django_db


def pdf_bytes(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def upload(name="set-a.pdf", data: bytes | None = None):
    return SimpleUploadedFile(name, data if data is not None else pdf_bytes())


@pytest.fixture
def w(company):
    return build_scoping_world(company)


def url(job, suffix=""):
    return f"/api/v1/c/{job.company.slug}/jobs/{job.pk}/assessment{suffix}"


def make_set(api, user, job, *, max_marks=50, pass_marks=20, instructions="Answer all."):
    resp = api(user).put(
        url(job), {"maxMarks": max_marks, "passMarks": pass_marks, "instructions": instructions}
    )
    assert resp.status_code == 200, resp.content
    return resp.json()


def add_file(api, user, job, *, kind="paper", label="Set A", name="a.pdf", data=None, **extra):
    return api(user).post(
        url(job, "/files"),
        {"file": upload(name, data), "label": label, "kind": kind},
        format="multipart",
        **extra,
    )


# --- GET / PUT -----------------------------------------------------------------------------------


def test_empty_state_then_create(api, w):
    got = api(w.hr).get(url(w.j1)).json()
    assert got["exists"] is False and got["versionNo"] == 0 and got["papers"] == []
    assert got["canManage"] is True and got["answerKey"] is None
    body = make_set(api, w.hr, w.j1, max_marks=50, pass_marks=20.5, instructions="  Be quick \n")
    assert body["exists"] and body["versionNo"] == 1 and body["versioned"] is False
    assert body["maxMarks"] == 50.0 and body["passMarks"] == 20.5
    assert body["instructions"] == "Be quick"
    assert_event("assessments.assessment.created", count=1)


def test_edit_in_place_while_nobody_has_a_score(api, w):
    make_set(api, w.hr, w.j1)
    body = make_set(api, w.hr, w.j1, max_marks=60, pass_marks=None, instructions="New")
    assert body["versionNo"] == 1 and body["versioned"] is False and body["maxMarks"] == 60.0
    assert body["passMarks"] is None
    assert Assessment.objects.filter(job_post=w.j1).count() == 1
    assert_event("assessments.assessment.updated", count=1)


def test_saving_identical_values_changes_nothing(api, w):
    make_set(api, w.hr, w.j1)
    before = Event.objects.filter(event_type__startswith="assessments.").count()
    again = make_set(api, w.hr, w.j1)
    after = Event.objects.filter(event_type__startswith="assessments.").count()
    assert again["versioned"] is False and after == before


@pytest.mark.parametrize(
    ("payload", "field", "fragment"),
    [
        ({}, "maxMarks", "required"),
        ({"maxMarks": None}, "maxMarks", "required"),
        ({"maxMarks": 0}, "maxMarks", "greater than zero"),
        ({"maxMarks": -5}, "maxMarks", "negative"),
        ({"maxMarks": 12.25}, "maxMarks", "one decimal"),
        ({"maxMarks": "abc"}, "maxMarks", "number"),
        ({"maxMarks": True}, "maxMarks", "number"),
        ({"maxMarks": 1e9}, "maxMarks", "or fewer"),
        ({"maxMarks": 50, "passMarks": 50.5}, "passMarks", "more than the maximum"),
        ({"maxMarks": 50, "passMarks": -1}, "passMarks", "negative"),
        ({"maxMarks": 50, "passMarks": 10.55}, "passMarks", "one decimal"),
        ({"maxMarks": 50, "instructions": "x" * 10001}, "instructions", "characters or fewer"),
    ],
)
def test_validation_errors_name_the_field(api, w, payload, field, fragment):
    resp = api(w.hr).put(url(w.j1), payload)
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert fragment in " ".join(body["fieldErrors"][field])
    assert not Assessment.objects.exists()


def test_one_decimal_forms_are_accepted(api, w):
    for value in (50, "50", 50.0, "50.0", 49.9, "12.50"):
        resp = api(w.hr).put(url(w.j1), {"maxMarks": value})
        assert resp.status_code == 200, (value, resp.content)
    assert api(w.hr).put(url(w.j1), {"maxMarks": 99.5}).json()["maxMarks"] == 99.5


def test_stale_write_is_refused(api, w):
    first = make_set(api, w.hr, w.j1)
    api(w.hr).put(url(w.j1), {"maxMarks": 70})
    resp = api(w.hr).put(url(w.j1), {"maxMarks": 80, "expectedUpdatedAt": first["updatedAt"]})
    assert_problem(resp, 409, "STALE_WRITE")


def test_malformed_job_id_is_404(api, w):
    resp = api(w.hr).get(f"/api/v1/c/vdtc/jobs/{uuid.uuid4()}/assessment")
    assert_problem(resp, 404, "NOT_FOUND")


# --- who may do what ---------------------------------------------------------------------------------


def test_permission_matrix_on_a_job(api, w):
    make_set(api, w.hr, w.j1)
    # read: HR admin, recruiter, the hiring manager of the job's department
    for user in (w.hr, w.rec, w.hm):
        assert api(user).get(url(w.j1)).status_code == 200
    # write: HR admin and hiring manager only; the recruiter is refused
    for user in (w.hr, w.hm):
        assert api(user).put(url(w.j1), {"maxMarks": 55}).status_code == 200
    assert_problem(api(w.rec).put(url(w.j1), {"maxMarks": 56}), 403, "FORBIDDEN")
    assert_problem(add_file(api, w.rec, w.j1), 403, "FORBIDDEN")
    # not in scope at all: 404
    for user in (w.panel_user, w.nobody):
        assert_problem(api(user).get(url(w.j1)), 404, "NOT_FOUND")
    assert_problem(api(w.hm).get(url(w.j2)), 404, "NOT_FOUND")  # another department's job


def test_panel_member_reads_but_cannot_change_the_test_set_of_their_job(api, w):
    make_set(api, w.hr, w.jp)
    add_file(api, w.hr, w.jp)
    got = api(w.panel_user).get(url(w.jp)).json()
    assert [p["label"] for p in got["papers"]] == ["Set A"]
    assert got["canManage"] is False and got["canViewAnswerKey"] is False
    assert "answerKey" not in got
    assert_problem(api(w.panel_user).put(url(w.jp), {"maxMarks": 10}), 403, "FORBIDDEN")
    assert_problem(add_file(api, w.panel_user, w.jp, label="X"), 403, "FORBIDDEN")


def test_other_company_is_denied(api, w, outsider):
    make_set(api, w.hr, w.j1)
    for method in ("get", "put"):
        assert_other_company_denied(api(outsider), method, url(w.j1), {"maxMarks": 5})
    # a member of the other company who guesses this company's slug and job id
    assert_other_company_denied(api(outsider), "get", url(w.j1, "/files/" + str(uuid.uuid4())))


# --- files ---------------------------------------------------------------------------------------------


def test_files_need_the_test_set_first(api, w):
    assert_problem(add_file(api, w.hr, w.j1), 409, "STATE_NOT_ALLOWED")


def test_add_papers_and_answer_key_and_view_them(api, w):
    make_set(api, w.hr, w.j1)
    first = add_file(api, w.hr, w.j1, label="Set A")
    assert first.status_code == 201 and first.json()["versioned"] is False
    add_file(api, w.hr, w.j1, label="Set B", name="b.pdf")
    key = add_file(api, w.hr, w.j1, kind="answer_key", label="", name="key.pdf").json()
    assert [p["label"] for p in key["papers"]] == ["Set A", "Set B"]
    assert (
        key["answerKey"]["fileName"] == "answer-key.pdf"
        and key["answerKey"]["label"] == "Answer key"
    )
    paper_doc = key["papers"][0]["documentId"]
    resp = api(w.hr).get(f"/api/v1/c/vdtc/documents/{paper_doc}/view")
    assert resp.status_code == 200 and resp["Content-Type"] == "application/pdf"
    assert_event("document.viewed", count=1)
    assert_event("assessments.file.added", count=3)


def test_labels_are_unique_and_required_for_papers(api, w):
    make_set(api, w.hr, w.j1)
    add_file(api, w.hr, w.j1, label="Set A")
    dup = add_file(api, w.hr, w.j1, label="  set a ")
    assert (
        "already a paper" in assert_problem(dup, 400, "VALIDATION_ERROR")["fieldErrors"]["label"][0]
    )
    missing = add_file(api, w.hr, w.j1, label="")
    assert "label" in assert_problem(missing, 400, "VALIDATION_ERROR")["fieldErrors"]
    assert AssessmentFile.objects.count() == 1


def test_only_pdf_files_up_to_10_mb(api, w):
    make_set(api, w.hr, w.j1)
    assert_problem(
        add_file(api, w.hr, w.j1, name="a.docx", data=b"PK\x03\x04"), 400, "FILE_TYPE_NOT_ALLOWED"
    )
    assert_problem(
        add_file(api, w.hr, w.j1, name="a.pdf", data=b"not a pdf"), 400, "FILE_CONTENT_MISMATCH"
    )
    big = b"%PDF-1.4\n" + b"0" * (services.FILE_MAX_BYTES + 10)
    assert_problem(add_file(api, w.hr, w.j1, name="big.pdf", data=big), 413, "FILE_TOO_LARGE")
    resp = api(w.hr).post(url(w.j1, "/files"), {"label": "Set A"}, format="multipart")
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert not AssessmentFile.objects.exists()


def test_at_most_ten_papers(api, w):
    make_set(api, w.hr, w.j1)
    for n in range(services.MAX_PAPERS):
        assert add_file(api, w.hr, w.j1, label=f"Set {n}").status_code == 201
    assert_problem(add_file(api, w.hr, w.j1, label="One more"), 409, "CONFLICT")


def test_second_answer_key_replaces_the_first(api, w):
    make_set(api, w.hr, w.j1)
    add_file(api, w.hr, w.j1, kind="answer_key", label="", name="k1.pdf")
    body = add_file(api, w.hr, w.j1, kind="answer_key", label="", name="k2.pdf").json()
    assert body["answerKey"]["fileName"] == "answer-key.pdf"
    assert AssessmentFile.objects.filter(kind="answer_key").count() == 1


def test_remove_a_file(api, w):
    make_set(api, w.hr, w.j1)
    file_id = add_file(api, w.hr, w.j1).json()["fileId"]
    resp = api(w.hr).delete(url(w.j1, f"/files/{file_id}"))
    assert resp.status_code == 200 and resp.json()["papers"] == []
    assert_problem(api(w.hr).delete(url(w.j1, f"/files/{file_id}")), 404, "NOT_FOUND")
    assert_problem(api(w.rec).delete(url(w.j1, f"/files/{uuid.uuid4()}")), 403, "FORBIDDEN")


def test_attach_twice_with_the_same_idempotency_key_runs_once(api, w):
    make_set(api, w.hr, w.j1)
    key = str(uuid.uuid4())
    one = add_file(api, w.hr, w.j1, HTTP_IDEMPOTENCY_KEY=key)
    two = add_file(api, w.hr, w.j1, HTTP_IDEMPOTENCY_KEY=key)
    assert one.status_code == two.status_code == 201
    assert one.json()["fileId"] == two.json()["fileId"]
    assert AssessmentFile.objects.count() == 1
    assert_event("assessments.file.added", count=1)


def test_file_attach_is_company_bound(api, w):
    make_set(api, w.hr, w.j1)
    item = AssessmentFile.objects.get(pk=add_file(api, w.hr, w.j1).json()["fileId"])
    assert item.document.company_id == w.company.pk
    assert item.document.owner_id == item.pk and item.document.owner_type == "assessment.paper"


# --- the answer key ------------------------------------------------------------------------------------


@pytest.fixture
def keyed(api, w):
    """Job jp with papers and an answer key; panel members sit on it."""
    make_set(api, w.hr, w.jp)
    add_file(api, w.hr, w.jp, label="Set A")
    add_file(api, w.hr, w.jp, kind="answer_key", label="", name="key.pdf")
    keyed_doc = AssessmentFile.objects.get(kind="answer_key").document_id
    paper_doc = AssessmentFile.objects.get(kind="paper").document_id
    return w, str(paper_doc), str(keyed_doc)


def doc(user_api, company, document_id, action="view"):
    return user_api.get(f"/api/v1/c/{company.slug}/documents/{document_id}/{action}")


def test_answer_key_is_hidden_from_recruiter_and_panel(api, keyed):
    w, paper, key = keyed
    for user in (w.rec, w.panel_user):
        payload = api(user).get(url(w.jp)).json()
        assert "answerKey" not in payload and payload["canViewAnswerKey"] is False
        assert "key.pdf" not in str(payload)
        for action in ("view", "download"):
            assert_problem(doc(api(user), w.company, key, action), 403, "FORBIDDEN")
        assert_problem(api(user).post(f"/api/v1/c/vdtc/documents/{key}/printed"), 403, "FORBIDDEN")
        assert doc(api(user), w.company, paper).status_code == 200  # papers are fine


def test_answer_key_visible_to_hr_admin_and_hiring_manager(api, w, company):
    make_set(api, w.hr, w.j1)
    add_file(api, w.hr, w.j1, label="Set A")
    add_file(api, w.hm, w.j1, kind="answer_key", label="", name="key.pdf")
    key_doc = str(AssessmentFile.objects.get(kind="answer_key").document_id)
    for user in (w.hr, w.hm):
        payload = api(user).get(url(w.j1)).json()
        assert payload["answerKey"]["fileName"] == "answer-key.pdf" and payload["canViewAnswerKey"]
        assert doc(api(user), company, key_doc).status_code == 200
    assert_problem(doc(api(w.rec), company, key_doc), 403, "FORBIDDEN")


def test_recruiter_cannot_upload_or_remove_the_answer_key(api, w):
    make_set(api, w.hr, w.j1)
    resp = add_file(api, w.rec, w.j1, kind="answer_key")
    assert_problem(resp, 403, "FORBIDDEN")
    assert not AssessmentFile.objects.exists()


def test_panel_member_of_the_job_can_view_papers_but_others_get_404(api, keyed):
    w, paper, key = keyed
    assert doc(api(w.panel_user), w.company, paper).status_code == 200
    assert doc(api(w.other_panelist), w.company, paper).status_code == 200
    # a user who is not on this job's panel (and has no staff scope over it)
    assert_problem(doc(api(w.nobody), w.company, paper), 403, "FORBIDDEN")
    assert_problem(api(w.nobody).get(url(w.jp)), 404, "NOT_FOUND")


def test_hiring_manager_outside_the_job_scope_cannot_open_its_papers(api, keyed):
    w, paper, key = keyed  # jp is in department 2; w.hm only has department 1
    assert_problem(doc(api(w.hm), w.company, paper), 403, "FORBIDDEN")


def test_papers_of_another_company_are_404(api, keyed, outsider, other_company):
    w, paper, key = keyed
    assert_problem(doc(api(outsider), other_company, paper), 404, "NOT_FOUND")


def test_viewing_downloading_and_printing_are_logged(api, keyed):
    w, paper, _key = keyed
    doc(api(w.hr), w.company, paper)
    doc(api(w.hr), w.company, paper, "download")
    assert api(w.hr).post(f"/api/v1/c/vdtc/documents/{paper}/printed").status_code == 204
    assert_event("document.viewed", count=1)
    assert_event("document.downloaded", count=1)
    assert_event("document.printed", count=1)


def test_a_recruiter_can_open_a_paper_but_not_print_it(api, keyed):
    w, paper, _key = keyed
    assert doc(api(w.rec), w.company, paper).status_code == 200
    assert_problem(api(w.rec).post(f"/api/v1/c/vdtc/documents/{paper}/printed"), 403, "FORBIDDEN")
    assert api(w.panel_user).post(f"/api/v1/c/vdtc/documents/{paper}/printed").status_code == 204
    assert api(w.hr).post(f"/api/v1/c/vdtc/documents/{paper}/printed").status_code == 204


# --- versioning once a score exists ---------------------------------------------------------------------


@pytest.fixture
def scored(api, w):
    """j1 with two papers and an answer key, and one result entered against version 1."""
    make_set(api, w.hr, w.j1)
    add_file(api, w.hr, w.j1, label="Set A")
    add_file(api, w.hr, w.j1, label="Set B", name="b.pdf")
    add_file(api, w.hr, w.j1, kind="answer_key", label="", name="key.pdf")
    v1 = Assessment.objects.get(job_post=w.j1)
    app = ApplicationFactory(job_post=w.j1)
    AssessmentResultFactory(application=app, assessment=v1)
    return v1


def test_change_after_a_score_exists_makes_a_new_version(api, w, scored):
    body = make_set(api, w.hr, w.j1, max_marks=80, pass_marks=30, instructions="Changed")
    assert body["versionNo"] == 2 and body["versioned"] is True and body["maxMarks"] == 80.0
    assert [p["label"] for p in body["papers"]] == ["Set A", "Set B"]  # files copied
    assert body["answerKey"]["fileName"] == "answer-key.pdf"
    assert body["scored"] is False  # nothing scored against version 2 yet
    v1 = Assessment.objects.get(job_post=w.j1, version_no=1)
    assert v1.max_marks == 50 and v1.instructions == "Answer all." and v1.locked is True
    assert (
        v1.files.count() == 3
        and Assessment.objects.get(job_post=w.j1, version_no=2).files.count() == 3
    )
    assert_event("assessments.assessment.versioned", count=1)
    # the result still counts against version 1
    assert v1.results.count() == 1


def test_version_bump_runs_once_when_repeated(api, w, scored):
    first = make_set(api, w.hr, w.j1, max_marks=80)
    again = make_set(api, w.hr, w.j1, max_marks=80)  # same values: lands on version 2, no change
    assert first["versionNo"] == again["versionNo"] == 2
    assert again["versioned"] is False
    assert Assessment.objects.filter(job_post=w.j1).count() == 2
    assert_event("assessments.assessment.versioned", count=1)


def test_adding_and_removing_a_file_after_a_score_makes_a_version(api, w, scored):
    body = add_file(api, w.hr, w.j1, label="Set C", name="c.pdf").json()
    assert body["versionNo"] == 2 and body["versioned"] is True
    assert [p["label"] for p in body["papers"]] == ["Set A", "Set B", "Set C"]
    assert scored.files.count() == 3  # version 1 untouched
    remove = api(w.hr).delete(url(w.j1, f"/files/{body['papers'][0]['id']}")).json()
    assert remove["versionNo"] == 2 and remove["versioned"] is False  # version 2 has no scores
    assert [p["label"] for p in remove["papers"]] == ["Set B", "Set C"]


def test_removing_after_a_score_creates_the_next_version_without_it(api, w, scored):
    paper_a = scored.files.get(label="Set A")
    body = api(w.hr).delete(url(w.j1, f"/files/{paper_a.pk}")).json()
    assert body["versionNo"] == 2 and body["versioned"] is True
    assert [p["label"] for p in body["papers"]] == ["Set B"]
    assert scored.files.filter(label="Set A").exists()  # the scored version keeps its paper


def test_old_versions_papers_stay_viewable(api, w, scored):
    old_doc = str(scored.files.get(label="Set A").document_id)
    make_set(api, w.hr, w.j1, max_marks=80)
    assert doc(api(w.hr), w.company, old_doc).status_code == 200


# --- marks validation for score entry (U26) ------------------------------------------------------------


def test_validate_marks_service(w):
    a = Assessment.objects.create(job_post=w.j1, version_no=1, max_marks=50)
    from decimal import Decimal

    from core.errors import ValidationFailed

    assert services.validate_marks(a, "32.5") == Decimal("32.5")
    assert services.validate_marks(a, 50) == Decimal("50.0")
    assert services.validate_marks(a, None) is None
    assert services.validate_marks(a, None, attended=False) is None
    for bad in (50.5, 51, -1, "12.55", "x"):
        with pytest.raises(ValidationFailed) as err:
            services.validate_marks(a, bad)
        assert "marks" in err.value.field_errors
    with pytest.raises(ValidationFailed):
        services.validate_marks(a, 10, attended=False)


# --- readiness and clone ---------------------------------------------------------------------------------


def test_readiness_needs_max_marks(api, w):
    ready = registries.job_readiness.get("assessments")
    assert ready(w.j1) == ["MAX_MARKS_MISSING"]
    make_set(api, w.hr, w.j1)
    assert ready(w.j1) == []


def test_a_rehire_job_is_ready_without_a_test_set(api, w):
    """User decision 15-12-2026: rehire jobs skip the test (AS-284). Found by U58 (QUESTION-U58-01)."""
    from apps.requisitions.factories import RequisitionFactory
    from apps.requisitions.models import Requisition

    rehire = dict(
        reason=Requisition.REASON_REHIRE,
        former_employee_name="Asha Rao",
        former_employee_id="E-1042",
    )
    if w.j1.requisition_id:
        Requisition.objects.filter(pk=w.j1.requisition_id).update(**rehire)
    else:
        w.j1.requisition = RequisitionFactory(company=w.company, **rehire)
        w.j1.save(update_fields=["requisition"])
    w.j1.refresh_from_db()
    ready = registries.job_readiness.get("assessments")
    assert ready(w.j1) == []
    make_set(api, w.hr, w.j1)  # a test set added later is fine too (max marks are always set)
    assert ready(w.j1) == []


def test_clone_hook_copies_latest_version_and_is_safe_to_repeat(api, w, scored, ctx_for):
    make_set(api, w.hr, w.j1, max_marks=80, pass_marks=30, instructions="Latest")
    hook = registries.job_clone_hooks.get("assessments")
    ctx = ctx_for(w.hr, w.company)
    hook(source_job=w.j1, new_job=w.j2, ctx=ctx)
    hook(source_job=w.j1, new_job=w.j2, ctx=ctx)  # runs twice: nothing more
    copy = Assessment.objects.get(job_post=w.j2)
    assert (copy.version_no, copy.max_marks, copy.pass_marks, copy.instructions) == (
        1,
        80,
        30,
        "Latest",
    )
    assert copy.files.count() == 3 and copy.locked is False
    hook(source_job=w.jn, new_job=w.jp, ctx=ctx)  # source without a test set: nothing
    assert not Assessment.objects.filter(job_post=w.jp).exists()
    # the copy is its own: editing it does not touch the source
    make_set(api, w.hr, w.j2, max_marks=10, pass_marks=None)
    assert Assessment.objects.get(job_post=w.j1, version_no=2).max_marks == 80


# --- the answer key stays out of events (L7) ---------------------------------------------------------


def test_answer_key_events_carry_neither_label_nor_file_name(api, w):
    make_set(api, w.hr, w.j1)
    add_file(api, w.hr, w.j1, kind="answer_key", label="Secret label", name="solutions-v7.pdf")
    key = AssessmentFile.objects.get(kind="answer_key")
    api(w.hr).delete(url(w.j1, f"/files/{key.pk}"))
    rows = Event.objects.filter(
        event_type__in=[
            "assessments.file.added",
            "assessments.file.removed",
            "document.uploaded",
        ]
    )
    assert rows.count() >= 3
    blob = " ".join(str(e.payload) for e in rows)
    assert "solutions-v7" not in blob and "Secret label" not in blob
    assert key.document.original_filename == "answer-key.pdf"


def test_paper_events_still_name_the_paper(api, w):
    make_set(api, w.hr, w.j1)
    add_file(api, w.hr, w.j1, label="Set A", name="set-a.pdf")
    event = Event.objects.get(event_type="assessments.file.added")
    assert event.payload["label"] == "Set A" and event.payload["filename"] == "set-a.pdf"
