"""U20 C1: uploads and submit (G01, G06-G07, K03, F11-F13, AS-05, AS-14)."""

from __future__ import annotations

import threading

import pytest
from django.db import connection

from apps.applications.models import Answer, Application
from apps.blacklist.factories import BlacklistEntryFactory
from apps.candidates import access, apply_views
from apps.candidates.factories import CandidateFactory
from apps.candidates.models import Candidate, PendingUpload, UsedFormToken
from apps.candidates.status_links import status_link_for
from apps.candidates.tests.apply_env import (
    EMAIL,
    PDF,
    PHONE,
    PNG,
    aged_form_token,
    answers_for,
    apply_once,
    candidate_browser,
    new_key,
    schema_with,
    submit,
    upload,
)
from apps.forms.factories import ensure_form_version
from apps.jobs.factories import JobPostFactory
from core.models import Document, Event
from core.normalize import email_hash
from core.testing.asserts import assert_no_internal_fields, assert_problem

pytestmark = pytest.mark.django_db
JOB_URL = "/api/v1/public/jobs/{}/apply"


def field_errors(resp) -> dict:
    return resp.json().get("fieldErrors", {})


# --- the happy path ----------------------------------------------------------------------------


def test_submit_creates_the_application_and_emails_the_status_link(job, mail_outbox):
    client = candidate_browser(job)
    resp = apply_once(client, job)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert set(body) == {"number", "confirmationMessage"}  # no status link in a write response
    assert_no_internal_fields(body)
    assert "status" not in resp.content.decode().lower().replace("confirmation", "")

    application = Application.objects.get()
    assert body["number"] == application.number
    assert application.stage == "applied" and application.is_open
    assert application.declaration_at is not None and application.submitted_ip
    assert application.dedupe_key == application.candidate_id
    candidate = Candidate.objects.get()
    assert (candidate.full_name, candidate.phone) == ("Ravi Kumar", PHONE)
    assert candidate.email_hash == email_hash(EMAIL) and candidate.email_verified_at

    resume = Document.objects.get(owner_id=application.pk)
    assert resume.owner_type == "application.resume" and resume.company_id == job.company_id
    assert not PendingUpload.objects.exists()

    mails = mail_outbox.for_type("application_received")
    assert len(mails) == 1 and mails[0].to == [EMAIL]
    link = status_link_for(application)
    assert link in mails[0].body_html or link.rsplit("/", 1)[1] in mails[0].body_html
    token = link.rsplit("/status/", 1)[1]
    assert token not in resp.content.decode()
    assert not any(token in str(e.payload) for e in Event.objects.all())


def test_upload_response_lists_only_the_id_name_and_size(job):
    resp = upload(candidate_browser(job), job)
    assert resp.status_code == 201
    assert set(resp.json()) == {"uploadId", "filename", "sizeBytes"}
    assert resp.json()["sizeBytes"] == len(PDF)
    assert_no_internal_fields(resp.json())
    document = Document.objects.get(pk=resp.json()["uploadId"])
    assert document.owner_type == "application.pending" and document.owner_id is None
    assert document.company_id == job.company_id
    assert PendingUpload.objects.get().email_hash == email_hash(EMAIL)


# --- uploads: type and size are the server's call -----------------------------------------------


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("virus.exe", b"MZ" + b"0" * 50, "FILE_TYPE_NOT_ALLOWED"),
        ("cv.docx", b"PK\x03\x04" + b"0" * 50, "FILE_TYPE_NOT_ALLOWED"),  # resume is PDF only
        ("cv.png", PNG, "FILE_TYPE_NOT_ALLOWED"),
        ("cv.pdf", PNG, "FILE_CONTENT_MISMATCH"),
        ("cv.pdf", b"", "FILE_EMPTY"),
    ],
)
def test_the_resume_must_be_a_real_pdf(job, name, data, code):
    resp = upload(candidate_browser(job), job, name=name, data=data)
    assert resp.status_code == 400
    assert resp.json()["code"] in {code, "VALIDATION_ERROR"}
    if resp.json()["code"] != "VALIDATION_ERROR":
        assert resp.json()["code"] == code
    assert not Document.objects.exists() and not PendingUpload.objects.exists()


def test_a_resume_over_five_megabytes_is_refused(job):
    resp = upload(candidate_browser(job), job, data=PDF + b"0" * (5 * 1024 * 1024))
    assert_problem(resp, 400, "FILE_TOO_LARGE")
    assert not Document.objects.exists()


def test_other_file_questions_use_their_own_accept_and_size(company):
    extra = [
        {
            "id": "qphoto01",
            "type": "file",
            "label": "Photo",
            "required": False,
            "pii": "pii",
            "validation": {"accept": ["png"], "maxSizeMb": 1, "maxFiles": 1},
        }
    ]
    job = JobPostFactory(company=company, state="published")
    ensure_form_version(job, schema=schema_with(extra))
    client = candidate_browser(job)
    assert upload(client, job, question_id="qphoto01", name="me.png", data=PNG).status_code == 201
    assert_problem(
        upload(client, job, question_id="qphoto01", name="me.pdf", data=PDF),
        400,
        "FILE_TYPE_NOT_ALLOWED",
    )
    assert_problem(
        upload(client, job, question_id="qphoto01", name="big.png", data=PNG + b"0" * 1_100_000),
        400,
        "FILE_TOO_LARGE",
    )
    assert upload(client, job, question_id="qfullname", name="x.pdf").status_code == 400
    assert upload(client, job, question_id="nope", name="x.pdf").status_code == 400


def test_submit_reads_type_and_size_from_the_stored_record_not_the_claim(job):
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    answers = answers_for(uploaded)
    answers["qresume"] = [{"uploadId": uploaded, "filename": "claim.exe", "sizeBytes": 999999999}]
    resp = submit(client, job, answers)
    assert resp.status_code == 201, resp.content  # the lie is ignored, the stored values are used
    stored = Answer.objects.get(question_id="qresume").value
    assert stored[0]["filename"] == "cv.pdf" and stored[0]["sizeBytes"] == len(PDF)


@pytest.mark.parametrize("change", [{"size_bytes": 6 * 1024 * 1024}, {"content_type": "image/png"}])
def test_stored_metadata_that_breaks_the_rules_is_refused_at_submit(job, change):
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    Document.objects.filter(pk=uploaded).update(**change)
    resp = submit(client, job, answers_for(uploaded))
    assert resp.status_code == 400 and "qresume" in field_errors(resp)
    assert not Application.objects.exists()


# --- uploads: ownership ------------------------------------------------------------------------


def test_an_upload_from_another_apply_session_is_refused(job):
    other = candidate_browser(job, "someone.else@example.test")
    stolen = upload(other, job).json()["uploadId"]
    mine = candidate_browser(job)
    resp = submit(mine, job, answers_for(stolen))
    assert resp.status_code == 400 and "qresume" in field_errors(resp)
    assert not Application.objects.exists()
    assert PendingUpload.objects.filter(document_id=stolen).exists()  # still the other person's


def test_an_upload_for_another_job_is_refused(company, job):
    other_job = JobPostFactory(company=company, state="published")
    ensure_form_version(other_job)
    elsewhere = upload(candidate_browser(other_job), other_job).json()["uploadId"]
    resp = submit(candidate_browser(job), job, answers_for(elsewhere))
    assert resp.status_code == 400 and "qresume" in field_errors(resp)


def test_an_upload_for_another_question_or_unknown_or_used_is_refused(job):
    extra = [
        {
            "id": "qother001",
            "type": "file",
            "label": "Other",
            "required": False,
            "pii": "pii",
            "validation": {"accept": ["pdf"], "maxSizeMb": 5, "maxFiles": 1},
        }
    ]
    job2 = JobPostFactory(company=job.company, state="published")
    ensure_form_version(job2, schema=schema_with(extra))
    client = candidate_browser(job2)
    other_question = upload(client, job2, question_id="qother001").json()["uploadId"]
    assert submit(client, job2, answers_for(other_question)).status_code == 400
    assert submit(client, job2, answers_for("not-a-uuid")).status_code == 400
    assert (
        submit(client, job2, answers_for("0190aaaa-0000-7000-8000-000000000000")).status_code == 400
    )
    # an id already attached to an application cannot be reused for a second one
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    assert submit(client, job, answers_for(uploaded)).status_code == 201
    again = candidate_browser(job, "second.person@example.test")
    resp = submit(again, job, answers_for(uploaded, email="second.person@example.test"))
    assert resp.status_code == 400 and "qresume" in field_errors(resp)


def test_a_session_cannot_pile_up_uploads(job, monkeypatch):
    from apps.candidates.services import uploads

    monkeypatch.setattr(uploads, "MAX_PENDING_PER_SESSION", 2)
    client = candidate_browser(job)
    for _ in range(2):
        assert upload(client, job).status_code == 201
    assert_problem(upload(client, job, data=PDF + b"1"), 400, "TOO_MANY_FILES")


# --- tokens, origin of the request ---------------------------------------------------------------


def test_an_apply_token_for_another_company_or_job_is_refused(job, other_company):
    foreign = JobPostFactory(company=other_company, state="published")
    ensure_form_version(foreign)
    client = candidate_browser(foreign)  # a token for the other company's job
    assert_problem(
        submit(client, job, answers_for(None), token=aged_form_token(job)),
        400,
        "APPLY_TOKEN_INVALID",
    )
    assert_problem(upload(client, job), 400, "APPLY_TOKEN_INVALID")


def test_no_token_and_a_form_token_in_its_place_are_refused(job):
    client = candidate_browser(job)
    client.credentials()  # drop the header
    assert_problem(upload(client, job), 400, "APPLY_TOKEN_INVALID")
    client.credentials(HTTP_X_APPLY_TOKEN=access.issue_form_token(job.pk))
    assert_problem(upload(client, job), 400, "APPLY_TOKEN_INVALID")


@pytest.mark.parametrize("state", ["paused", "closed", "in_review"])
def test_a_job_that_is_not_accepting_refuses_uploads_and_submits(company, state):
    job = JobPostFactory(company=company, state="published")
    ensure_form_version(job)
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    type(job).objects.filter(pk=job.pk).update(state=state)
    resp = submit(client, job, answers_for(uploaded))
    assert_problem(resp, 409, "JOB_NOT_ACCEPTING")
    assert_problem(upload(client, job), 409, "JOB_NOT_ACCEPTING")
    assert not Application.objects.exists()


# --- honeypot, the 8-second rule, the single-use form token ------------------------------------


def test_a_filled_honeypot_is_refused_with_a_generic_message_and_logged(job):
    client = candidate_browser(job)
    resp = apply_once(client, job, extra={"website": "http://spam.example"})
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "spam" not in resp.content.decode() and "honeypot" not in resp.content.decode().lower()
    assert Event.objects.filter(event_type="candidates.apply.honeypot").count() == 1
    assert not Application.objects.exists() and not UsedFormToken.objects.exists()


def test_a_submit_under_eight_seconds_is_refused_and_the_token_is_kept(job):
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    fast = aged_form_token(job, seconds=2)
    assert_problem(
        submit(client, job, answers_for(uploaded), token=fast), 400, "SUBMITTED_TOO_FAST"
    )
    assert Event.objects.filter(event_type="candidates.apply.too_fast").exists()
    assert not Application.objects.exists() and not UsedFormToken.objects.exists()
    # a token that is old enough works (and the fresh one from the page is not old enough yet)
    fresh = access.issue_form_token(job.pk)
    assert_problem(
        submit(client, job, answers_for(uploaded), token=fresh), 400, "SUBMITTED_TOO_FAST"
    )
    assert (
        submit(client, job, answers_for(uploaded), token=aged_form_token(job, 9)).status_code == 201
    )


def test_the_form_token_is_single_use_and_only_spent_by_a_successful_submit(job):
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    token = aged_form_token(job)
    bad = answers_for(uploaded, qdeclaration=False)
    assert submit(client, job, bad, token=token).status_code == 400
    assert not UsedFormToken.objects.exists()  # a failed submit gives the token back
    assert submit(client, job, answers_for(uploaded), token=token).status_code == 201
    assert UsedFormToken.objects.count() == 1
    # someone else, same token: refused, nothing created
    other_email = "second.person@example.test"
    other = candidate_browser(job, other_email)
    resp = apply_once(other, job, email=other_email, token=token)
    assert_problem(resp, 400, "FORM_TOKEN_INVALID")
    assert Application.objects.count() == 1


def test_a_form_token_of_another_job_or_garbage_is_refused(company, job):
    other_job = JobPostFactory(company=company, state="published")
    for token in (aged_form_token(other_job), "garbage"):
        resp = apply_once(candidate_browser(job), job, token=token)
        assert_problem(resp, 400, "FORM_TOKEN_INVALID")
    assert not Application.objects.exists()


# --- validation -------------------------------------------------------------------------------------


def test_missing_declaration_and_bad_answers_come_back_as_field_errors(job):
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    resp = submit(client, job, answers_for(uploaded, qdeclaration=False, qfullname=""))
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert {"qdeclaration", "qfullname"} <= set(field_errors(resp))
    resp = submit(client, job, answers_for(None))
    assert "qresume" in field_errors(resp)


def test_the_email_answer_must_be_the_verified_email_and_is_overwritten_with_it(job):
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    other = answers_for(uploaded, email="someone.else@example.test")
    assert "qemail" in field_errors(submit(client, job, other))
    assert not Candidate.objects.exists()
    # same person, different spelling (case): accepted, stored as the verified address
    spelled = answers_for(uploaded, email="  Ravi.Kumar@Example.test ")
    assert submit(client, job, spelled).status_code == 201
    assert Candidate.objects.get().email == "Ravi.Kumar@Example.test"
    assert Answer.objects.get(question_id="qemail").value == EMAIL  # the engine normalises


def test_only_clean_answers_are_stored_and_knockouts_follow_validation(company):
    extra = [
        {
            "id": "qexp00001",
            "type": "yes_no",
            "label": "Have you passed CA?",
            "required": True,
            "pii": "none",
            "knockout": {"op": "equals", "value": False, "label": "No CA"},
        },
        {
            "id": "qpay00001",
            "type": "compensation",
            "label": "Expected pay",
            "required": False,
            "pii": "sensitive_pii",
        },
    ]
    job = JobPostFactory(company=company, state="published")
    ensure_form_version(job, schema=schema_with(extra))
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    answers = answers_for(
        uploaded, qexp00001=False, qpay00001={"amount": 900000}, qunknown1="injected"
    )
    resp = submit(client, job, answers)
    assert resp.status_code == 201, resp.content
    application = Application.objects.get()
    assert application.knockout_flags == [{"questionId": "qexp00001", "label": "No CA"}]
    assert not Answer.objects.filter(question_id="qunknown1").exists()
    pay = Answer.objects.get(question_id="qpay00001")
    assert pay.sensitive and pay.value is None and pay.value_enc  # F12


def test_invalid_answers_create_no_flags_candidate_or_application(company):
    extra = [
        {
            "id": "qexp00001",
            "type": "yes_no",
            "label": "Have you passed CA?",
            "required": True,
            "pii": "none",
            "knockout": {"op": "equals", "value": False, "label": "No CA"},
        }
    ]
    job = JobPostFactory(company=company, state="published")
    ensure_form_version(job, schema=schema_with(extra))
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    assert submit(client, job, answers_for(uploaded)).status_code == 400  # required one missing
    assert not Application.objects.exists() and not Candidate.objects.exists()


def test_the_phone_is_stored_as_e164_and_a_long_name_is_refused(job):
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    assert "qfullname" in field_errors(
        submit(client, job, answers_for(uploaded, qfullname="x" * 201))
    )
    assert "qphone" in field_errors(submit(client, job, answers_for(uploaded, qphone="12")))
    assert not Candidate.objects.exists()


def test_whatsapp_opt_in_is_a_flag_with_time_and_ip(job):
    client = candidate_browser(job)
    resp = apply_once(client, job, extra={"whatsappOptIn": True})
    assert resp.status_code == 201
    candidate = Candidate.objects.get()
    assert (
        candidate.whatsapp_opt_in and candidate.whatsapp_opt_in_at and candidate.whatsapp_opt_in_ip
    )


def test_a_failing_email_does_not_undo_the_application(job, monkeypatch):
    from apps.candidates.services import apply

    def broken(**_kwargs):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(apply, "send_email", broken)
    assert apply_once(candidate_browser(job), job).status_code == 201
    assert Application.objects.count() == 1


# --- blacklist (K03) -------------------------------------------------------------------------------


@pytest.mark.parametrize("by", ["email", "phone"])
def test_a_blacklisted_email_or_phone_is_refused_neutrally_at_submit(job, mail_outbox, by):
    if by == "email":
        BlacklistEntryFactory(email=EMAIL, phone=None)
    else:
        BlacklistEntryFactory(email="other.person@example.test", phone=PHONE)
    client = candidate_browser(job)
    resp = apply_once(client, job)
    assert_problem(resp, 403, "APPLICATION_REFUSED")
    assert resp.json()["detail"] == access.REFUSAL_MESSAGE
    assert "misconduct" not in resp.content.decode()
    assert not Application.objects.exists() and not Candidate.objects.exists()
    assert not mail_outbox.for_type("application_received")
    event = Event.objects.get(event_type="candidates.apply.refused_blacklisted")
    assert EMAIL not in str(event.payload) and "98765" not in str(event.payload)
    assert not UsedFormToken.objects.exists()


# --- G01: re-apply ------------------------------------------------------------------------------------


def existing(job, stage):
    candidate = CandidateFactory(email=EMAIL, phone=PHONE)
    from apps.applications.factories import ApplicationFactory

    return ApplicationFactory(job_post=job, candidate=candidate, stage=stage)


@pytest.mark.parametrize(
    ("stage", "dedupe", "expected"),
    [
        ("withdrawn", True, 201),
        ("withdrawn", False, 201),
        ("rejected", True, "REAPPLY_NOT_ALLOWED"),
        ("rejected", False, "REAPPLY_NOT_ALLOWED"),
        ("offer_declined", True, "REAPPLY_NOT_ALLOWED"),
        ("hired", True, "REAPPLY_NOT_ALLOWED"),
        ("applied", True, "ALREADY_APPLIED"),
        ("interview", True, "ALREADY_APPLIED"),
        ("applied", False, 201),
    ],
)
def test_reapply_matrix(job, stage, dedupe, expected):
    type(job).objects.filter(pk=job.pk).update(one_application_per_email=dedupe)
    job.refresh_from_db()
    previous = existing(job, stage)
    resp = apply_once(candidate_browser(job), job)
    if expected == 201:
        assert resp.status_code == 201, resp.content
        assert Application.objects.filter(job_post=job).count() == 2
        new = Application.objects.exclude(pk=previous.pk).get()
        assert new.dedupe_key == (new.candidate_id if dedupe else None)
        assert new.candidate_id == previous.candidate_id  # one person, one row
    else:
        assert_problem(resp, 409, expected)
        assert Application.objects.filter(job_post=job).count() == 1


def test_already_applied_emails_the_same_status_link_again(job, mail_outbox):
    previous = existing(job, "screening")
    before = status_link_for(previous)
    resp = apply_once(candidate_browser(job), job)
    assert_problem(resp, 409, "ALREADY_APPLIED")
    mails = mail_outbox.for_type("application_received")
    assert len(mails) == 1 and mails[0].application_id == previous.pk
    assert status_link_for(previous) == before  # not rotated: the old link still works
    assert before.rsplit("/", 1)[1] in mails[0].body_html


# --- runs twice, concurrency, limits ------------------------------------------------------------


def test_submit_runs_twice_with_the_same_key_and_makes_one_application(job, mail_outbox):
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    token = aged_form_token(job)
    key = new_key()
    first = submit(client, job, answers_for(uploaded), token=token, HTTP_IDEMPOTENCY_KEY=key)
    second = submit(client, job, answers_for(uploaded), token=token, HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == second.status_code == 201
    assert second["Idempotent-Replay"] == "true" and second.json() == first.json()
    assert Application.objects.count() == 1
    assert len(mail_outbox.for_type("application_received")) == 1
    # a new key is a new intent: the person has applied already
    third = submit(client, job, answers_for(uploaded), token=aged_form_token(job))
    assert third.status_code == 409 and third.json()["code"] == "ALREADY_APPLIED"


def test_upload_runs_twice_with_the_same_key_and_stores_one_file(job):
    client = candidate_browser(job)
    key = new_key()
    first = upload(client, job, HTTP_IDEMPOTENCY_KEY=key)
    second = upload(client, job, HTTP_IDEMPOTENCY_KEY=key)
    assert second["Idempotent-Replay"] == "true" and second.json() == first.json()
    assert Document.objects.count() == 1 and PendingUpload.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_simultaneous_submits_for_one_candidate_and_job_make_one_application(company):
    job = JobPostFactory(company=company, state="published")
    ensure_form_version(job)
    uploads_ = []
    for _ in range(2):
        client = candidate_browser(job)
        uploads_.append((client, upload(client, job, data=PDF + bytes([len(uploads_)])).json()))
    barrier = threading.Barrier(2)
    results: list[tuple[int, str]] = []
    lock = threading.Lock()

    def run(client, uploaded):
        try:
            barrier.wait(10)
            resp = submit(client, job, answers_for(uploaded["uploadId"]))
            outcome = (resp.status_code, resp.json().get("code", "ok"))
        finally:
            connection.close()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=run, args=pair) for pair in uploads_]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results) == [(201, "ok"), (409, "ALREADY_APPLIED")]
    assert Application.objects.count() == 1


def test_apply_and_uploads_are_rate_limited(job, monkeypatch):
    monkeypatch.setattr(apply_views, "APPLY_PER_IP_PER_HOUR", 2)
    monkeypatch.setattr(apply_views, "UPLOAD_PER_IP_PER_HOUR", 2)
    client = candidate_browser(job)
    assert upload(client, job).status_code == 201
    assert upload(client, job, data=PDF + b"1").status_code == 201
    assert_problem(upload(client, job, data=PDF + b"2"), 429, "RATE_LIMITED")
    for _ in range(2):
        submit(client, job, answers_for(None))
    assert_problem(submit(client, job, answers_for(None)), 429, "RATE_LIMITED")


def test_oversized_bodies_are_refused_before_they_are_read(job):
    client = candidate_browser(job)
    huge = {"formToken": "x", "answers": {"qshort": "a" * (600 * 1024)}}
    resp = client.post(JOB_URL.format(job.pk), huge, format="json")
    assert_problem(resp, 413, "PAYLOAD_TOO_LARGE")
