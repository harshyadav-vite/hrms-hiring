"""U20 C5: fixes from the security review (H1 file answers, M1 section filter, M2 pending uploads,
L1 phone blacklist on the cleaned value, L2 resend cooldown, L3 neutral refusal)."""

from __future__ import annotations

import datetime as dt
import threading

import pytest
from django.db import connection
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Answer, Application
from apps.blacklist.factories import BlacklistEntryFactory
from apps.blacklist.models import BlacklistEntry
from apps.candidates import access
from apps.candidates.models import PendingUpload
from apps.candidates.services.uploads import purge_pending_uploads
from apps.candidates.status_links import status_link_for
from apps.candidates.tests.apply_env import (
    EMAIL,
    PDF,
    PHONE,
    answers_for,
    apply_once,
    candidate_browser,
    submit,
    upload,
)
from core.models import Document, DocumentBlob, Event
from core.registries import status_sections
from core.testing.asserts import assert_problem
from core.testing.clients import anonymous_client

pytestmark = pytest.mark.django_db


def errors_of(resp) -> dict:
    return resp.json().get("fieldErrors", {})


# --- H1: a file answer is only ever what this session uploaded ---------------------------------


@pytest.fixture
def somebody_elses_document(job):
    """A stored document that belongs to another application (not a pending upload)."""
    other = ApplicationFactory(job_post=job)
    other_doc = upload(candidate_browser(job, "victim@example.test"), job).json()["uploadId"]
    Document.objects.filter(pk=other_doc).update(owner_type="application.resume", owner_id=other.pk)
    PendingUpload.objects.filter(document_id=other_doc).delete()
    return other_doc


def test_a_document_id_only_resume_is_refused_and_nothing_is_stored(job, somebody_elses_document):
    client = candidate_browser(job)
    answers = answers_for(None)
    answers["qresume"] = [
        {"documentId": somebody_elses_document, "filename": "cv.pdf", "sizeBytes": 1}
    ]
    resp = submit(client, job, answers)
    assert resp.status_code == 400 and "qresume" in errors_of(resp)
    assert not Application.objects.filter(job_post=job, answers__question_id="qresume").exists()
    assert not Answer.objects.filter(question_id="qresume").exists()


def test_a_mixed_list_of_upload_and_document_ids_is_refused(job, somebody_elses_document):
    client = candidate_browser(job)
    mine = upload(client, job).json()["uploadId"]
    answers = answers_for(mine)
    answers["qresume"] = [
        {"uploadId": mine, "filename": "cv.pdf", "sizeBytes": 1},
        {"documentId": somebody_elses_document, "filename": "x.pdf", "sizeBytes": 1},
    ]
    resp = submit(client, job, answers)
    assert resp.status_code == 400 and "qresume" in errors_of(resp)
    assert Application.objects.count() == 1  # only the fixture's other application


def test_a_document_id_next_to_a_real_upload_id_is_dropped_from_the_stored_answer(
    job, somebody_elses_document
):
    client = candidate_browser(job)
    mine = upload(client, job).json()["uploadId"]
    answers = answers_for(mine)
    answers["qresume"] = [
        {"uploadId": mine, "documentId": somebody_elses_document, "filename": "z", "sizeBytes": 1}
    ]
    assert submit(client, job, answers).status_code == 201
    stored = Answer.objects.get(question_id="qresume").value
    # the kernel turns the upload into the application's own document reference
    assert stored == [{"documentId": mine, "filename": "cv.pdf", "sizeBytes": len(PDF)}]
    assert somebody_elses_document not in str(stored)
    resume = Document.objects.get(pk=mine)
    assert resume.owner_type == "application.resume" and resume.owner_id is not None


def test_another_sessions_upload_id_is_still_refused(job):
    stolen = upload(candidate_browser(job, "other.person@example.test"), job).json()["uploadId"]
    resp = submit(candidate_browser(job), job, answers_for(stolen))
    assert resp.status_code == 400 and "qresume" in errors_of(resp)


@pytest.mark.parametrize("item", ["a-string", 7, None, {}, {"uploadId": 5}, {"documentId": 1}])
def test_malformed_file_items_are_field_errors_not_stored(job, item):
    resp = submit(candidate_browser(job), job, answers_for(None, qresume=[item]))
    assert resp.status_code == 400 and "qresume" in errors_of(resp)
    assert not Application.objects.exists()


# --- M1: the section filter ---------------------------------------------------------------------


@pytest.fixture
def sections():
    saved = dict(status_sections._items)
    yield status_sections
    status_sections._items.clear()
    status_sections._items.update(saved)


def page_sections(application) -> dict:
    from apps.candidates.public_status import sections_for

    return sections_for(application)


@pytest.mark.parametrize(
    "key",
    [
        "interviewer",
        "interviewerName",
        "interviewer_name",
        "Interviewer-Name",
        "recruiter",
        "owner",
        "assignedTo",
        "assigned_to",
        "actor",
        "user",
        "createdBy",
        "updated_by",
        "verifiedBy",
        "candidateId",
        "application_id",
        "email",
        "phone",
    ],
)
def test_a_section_with_a_staff_or_identity_key_anywhere_is_dropped(sections, key):
    application = ApplicationFactory()
    sections.register("bad", lambda app: {"items": [{"id": "1", "meta": {key: "x"}}]}, order=1)
    sections.register("fine", lambda app: {"items": [{"id": "1", "title": "Round 1"}]}, order=2)
    assert list(page_sections(application)) == ["fine"]


def test_a_bare_item_id_is_allowed_so_sections_can_act_on_their_items(sections):
    application = ApplicationFactory()
    sections.register("docs", lambda app: {"items": [{"id": "abc", "label": "PAN card"}]})
    assert page_sections(application) == {"docs": {"items": [{"id": "abc", "label": "PAN card"}]}}


def test_a_provider_fields_allowlist_keeps_only_those_top_level_keys(sections):
    application = ApplicationFactory()
    sections.register(
        "docs",
        lambda app: {"items": [1], "dueOn": "x", "secret_note": "no", "other": 2},
        order=1,
        fields=["items", "dueOn"],
    )
    sections.register("open", lambda app: {"a": 1, "b": 2}, order=2)  # no allowlist: all keys
    result = page_sections(application)
    assert result["docs"] == {"items": [1], "dueOn": "x"}
    assert result["open"] == {"a": 1, "b": 2}
    assert sections.fields_of("docs") == frozenset({"items", "dueOn"})
    assert sections.fields_of("open") is None


def test_the_allowlist_runs_before_the_denylist_so_a_named_key_cannot_hide_a_bad_one(sections):
    application = ApplicationFactory()
    sections.register(
        "docs", lambda app: {"items": [1], "recruiter": "Asha"}, order=1, fields=["items"]
    )
    assert page_sections(application) == {"docs": {"items": [1]}}


# --- M2: pending uploads ------------------------------------------------------------------------


def age(document_id, hours: int):
    PendingUpload.objects.filter(document_id=document_id).update(
        created_at=timezone.now() - dt.timedelta(hours=hours)
    )


def test_purge_deletes_old_pending_uploads_their_files_and_orphan_bytes(job):
    client = candidate_browser(job)
    old = upload(client, job).json()["uploadId"]
    fresh = upload(client, job, data=PDF + b"fresh").json()["uploadId"]
    age(old, 25)
    age(fresh, 23)
    digest = Document.objects.get(pk=old).sha256_id
    result = purge_pending_uploads()
    assert result["deleted"] == 1
    assert not Document.objects.filter(pk=old).exists()
    assert not PendingUpload.objects.filter(document_id=old).exists()
    assert not DocumentBlob.objects.filter(sha256=digest).exists()
    assert (
        Document.objects.filter(pk=fresh).exists()
        and PendingUpload.objects.filter(document_id=fresh).exists()
    )


def test_purge_runs_twice_and_never_touches_attached_files(job):
    client = candidate_browser(job)
    assert apply_once(client, job).status_code == 201
    resume = Document.objects.get(owner_type="application.resume")
    Document.objects.filter(pk=resume.pk).update(created_at=timezone.now() - dt.timedelta(days=9))
    leftover = upload(candidate_browser(job, "left.over@example.test"), job).json()["uploadId"]
    age(leftover, 48)
    assert purge_pending_uploads()["deleted"] == 1
    assert purge_pending_uploads() == {"deleted": 0}
    assert Document.objects.filter(pk=resume.pk).exists()


def test_purge_keeps_a_blob_that_another_file_still_uses(job):
    client = candidate_browser(job)
    first = upload(client, job).json()["uploadId"]
    second = upload(candidate_browser(job, "second@example.test"), job).json()["uploadId"]
    assert Document.objects.get(pk=first).sha256_id == Document.objects.get(pk=second).sha256_id
    age(first, 30)
    purge_pending_uploads()
    assert not Document.objects.filter(pk=first).exists()
    assert DocumentBlob.objects.filter(sha256=Document.objects.get(pk=second).sha256_id).exists()


def test_the_purge_is_a_registered_daily_beat_task_that_records_a_job_run(job):
    from apps.candidates.schedules import SCHEDULES
    from apps.candidates.tasks import purge_pending_uploads_task
    from core.models import JobRun

    (schedule,) = SCHEDULES
    assert schedule.task == "candidates.purge_pending_uploads" and schedule.crontab
    assert purge_pending_uploads_task.name == schedule.task
    purge_pending_uploads_task()
    assert JobRun.objects.filter(name="candidates.purge_pending_uploads").exists()


@pytest.mark.django_db(transaction=True)
def test_parallel_uploads_cannot_pass_the_cap_together(job, monkeypatch):
    from apps.candidates.services import uploads

    monkeypatch.setattr(uploads, "MAX_PENDING_PER_SESSION", 3)
    # the cheap early check must not hide the race: let it always pass
    real_count = uploads._pending_count
    state = threading.local()

    def early_blind(email_hash, job_id):
        if not getattr(state, "locked", False):
            return 0
        return real_count(email_hash, job_id)

    real_lock = uploads._lock_session

    def lock(email_hash, job_id):
        real_lock(email_hash, job_id)
        state.locked = True

    monkeypatch.setattr(uploads, "_pending_count", early_blind)
    monkeypatch.setattr(uploads, "_lock_session", lock)
    codes: list[int] = []

    def worker(n: int) -> None:
        try:
            client = candidate_browser(job)
            codes.append(upload(client, job, data=PDF + str(n).encode()).status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes.count(201) == 3 and codes.count(400) == 5
    assert PendingUpload.objects.count() == 3


# --- L1: the phone blacklist uses the cleaned number --------------------------------------------


@pytest.mark.parametrize("typed", ["98765 43210", "+91 98765-43210", "09876543210", "9876543210"])
def test_a_blacklisted_phone_is_found_however_it_was_typed(job, typed):
    BlacklistEntryFactory(email="someone.else@example.test", phone=PHONE)
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    resp = submit(client, job, answers_for(uploaded, qphone=typed))
    assert resp.status_code == 403, resp.content
    assert resp.json()["code"] == "APPLICATION_REFUSED"
    assert not Application.objects.exists()


def test_an_invalid_phone_is_a_field_error_on_the_phone_question(job):
    BlacklistEntryFactory(email="someone.else@example.test", phone=PHONE)
    client = candidate_browser(job)
    uploaded = upload(client, job).json()["uploadId"]
    resp = submit(client, job, answers_for(uploaded, qphone="12"))
    assert resp.status_code == 400 and "qphone" in errors_of(resp)


# --- L2: the resend cooldown --------------------------------------------------------------------


def test_already_applied_resends_the_link_at_most_once_per_ten_minutes(job, mail_outbox):
    client = candidate_browser(job)
    assert apply_once(client, job).status_code == 201
    application = Application.objects.get()
    assert len(mail_outbox.for_type("application_received")) == 1
    for _ in range(4):
        resp = apply_once(client, job)
        assert_problem(resp, 409, "ALREADY_APPLIED")
    assert len(mail_outbox.for_type("application_received")) == 2  # the first email + one resend
    assert (
        Event.objects.filter(
            event_type="candidates.apply.status_link_resent", subject_id=application.pk
        ).count()
        == 1
    )
    # another application is not held up by it
    other = candidate_browser(job, "second.person@example.test")
    assert apply_once(other, job, email="second.person@example.test").status_code == 201
    assert_problem(
        apply_once(other, job, email="second.person@example.test"), 409, "ALREADY_APPLIED"
    )
    assert len(mail_outbox.for_type("application_received")) == 4
    assert status_link_for(application)  # the link itself is unchanged


# --- L3: one neutral refusal ---------------------------------------------------------------------


def test_the_refusal_names_no_channel_and_is_the_same_for_email_and_phone(job):
    assert "email" not in access.REFUSAL_MESSAGE.lower()
    assert "phone" not in access.REFUSAL_MESSAGE.lower()
    bodies = []
    for entry in (
        {"email": EMAIL, "phone": None},
        {"email": "someone.else@example.test", "phone": PHONE},
    ):
        BlacklistEntry.objects.all().delete()
        BlacklistEntryFactory(**entry)
        client = candidate_browser(job)
        uploaded = upload(client, job).json()["uploadId"]
        resp = submit(client, job, answers_for(uploaded))
        body = assert_problem(resp, 403, "APPLICATION_REFUSED")
        body.pop("traceId")
        bodies.append(body)
        otp = anonymous_client().post(
            "/api/v1/public/otp/send",
            {"purpose": "apply", "email": EMAIL, "jobId": str(job.pk), "phone": PHONE},
            format="json",
        )
        assert_problem(otp, 403, "APPLICATION_REFUSED")
        assert otp.json()["detail"] == body["detail"]
    assert bodies[0] == bodies[1]
    assert Event.objects.filter(event_type="candidates.apply.refused_blacklisted").count() == 2
