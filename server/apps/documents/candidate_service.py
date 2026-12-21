"""What the candidate does with a document request: upload, answer, remove, submit (U22 C2).

Every call is made for the application behind the status link; the request and the item come from
that application, never from a client id. Uploads are stored straight onto their item
(``owner_type="documents.submission"``), so there are no loose upload ids to claim. Name, size and
type always come from the stored record (sniffed by ``put_file``), never from the client.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.applications.kernel import lock_application
from apps.documents import common, payloads, selectors
from apps.documents.models import DocumentRequest, DocumentSubmission
from apps.forms.engine import clean_answers, validate_answers
from apps.forms.engine.messages import error_messages
from core import storage
from core.errors import NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event
from core.models import Document

OWNER_TYPE = "documents.submission"
MAX_FILES_PER_REQUEST = 60
CLOSED = "This application is closed, so documents can no longer be changed or submitted."
LOCKED = "Your documents are with us for checking, or verified, so they cannot be changed now."


class FileLimitReached(ValidationFailed):
    code = "FILE_TOO_MANY"
    title = "Too many files for this item"


def current_for_candidate(application) -> DocumentRequest | None:
    return selectors.current_request(application.pk)


def section(application) -> dict | None:
    return payloads.public_documents_payload(
        current_for_candidate(application), company_active=application.company.status == "active"
    )


def _lock_request(application) -> DocumentRequest:
    """Lock the application, then its current request; the request must still be open for the
    candidate (``sent`` or ``sent_back``)."""
    locked = lock_application(application.pk)
    if not locked.is_open:
        raise StateNotAllowed(CLOSED)
    current = current_for_candidate(locked)
    if current is None:
        raise NotFound("No documents have been requested.")
    doc_request = DocumentRequest.objects.select_for_update().get(pk=current.pk)
    if doc_request.state not in common.OPEN_FOR_CANDIDATE:
        raise StateNotAllowed(LOCKED)
    return doc_request


def _item(doc_request: DocumentRequest, item_id: str):
    """``(question, submission)`` of an item of this request, else 404; a verified item is
    locked (I02)."""
    question = common.question_map(doc_request.snapshot).get(str(item_id))
    submission = (
        DocumentSubmission.objects.select_for_update()
        .filter(request=doc_request, item_id=str(item_id))
        .first()
        if question
        else None
    )
    if question is None or submission is None:
        raise NotFound("We could not find that item.")
    if submission.state == "verified":
        raise StateNotAllowed("This document is already verified and cannot be changed.")
    return question, submission


def _record(event_type, doc_request, submission, before, after, request, extra=None):
    record_event(
        event_type=event_type,
        company=doc_request.application.company,
        subject=doc_request,
        payload={
            "application_id": str(doc_request.application_id),
            "item_id": submission.item_id,
            "before": before,
            "after": after,
            **(extra or {}),
        },
        request=request,
        source="public",
    )


def _settle(submission: DocumentSubmission) -> None:
    """After a change: an item with a file or an answer is ``uploaded``; an empty one is
    ``waiting``, or stays ``needs_reupload`` while staff's request is still unmet."""
    has_content = submission.documents.exists() or submission.answer is not None
    if has_content and submission.state in ("waiting", "needs_reupload"):
        submission.state, submission.reason = "uploaded", ""
    elif not has_content and submission.state == "uploaded":
        submission.state = "waiting"
    submission.save()


def _preflight(application, item_id: str):
    """Read-only look (no lock) at the item the upload is for, so the file can be sniffed, scanned
    and stored before the application row is locked. Everything is checked again under the lock."""
    current = current_for_candidate(application)
    if current is None:
        raise NotFound("No documents have been requested.")
    question = common.question_map(current.snapshot).get(str(item_id))
    if question is None:
        raise NotFound("We could not find that item.")
    if not application.is_open:
        raise StateNotAllowed(CLOSED)
    if current.state not in common.OPEN_FOR_CANDIDATE:
        raise StateNotAllowed(LOCKED)
    if question["type"] != common.FILE_TYPE:
        raise ValidationFailed(
            "This item takes an answer, not a file.",
            field_errors={str(item_id): ["Type an answer instead."]},
        )
    return current, question


def _discard(document: Document, reason: str) -> None:
    """Take a stored file out of use (soft delete: the bytes and the row stay for the record)."""
    Document.objects.filter(pk=document.pk).update(
        status=Document.STATUS_INACTIVE,
        deactivated_at=timezone.now(),
        deactivation_reason=reason,
    )


def upload_file(application, *, item_id: str, upload, request=None) -> dict:
    """Store one file onto a file item. Limits are the item's own: ``accept`` and ``maxSizeMb``
    are enforced by ``put_file`` from the sniffed content, ``maxFiles`` from the stored count.

    The file is sniffed, scanned and written first, with no row lock held; the application is locked
    only to attach it, and a file that cannot be attached is taken out of use."""
    _current, question = _preflight(application, item_id)
    accept, max_bytes, max_files = common.file_rules(question)
    document = storage.put_file(
        data=upload.read(),
        filename=upload.name or "file",
        allowed=accept,
        max_bytes=max_bytes,
        owner_type=OWNER_TYPE,
        owner_id=None,
        company=application.company,
        kind="checklist",
        request=request,
    )
    try:
        with transaction.atomic():
            doc_request = _lock_request(application)
            _question, submission = _item(doc_request, item_id)
            if submission.documents.count() >= max_files:
                raise FileLimitReached(
                    f"You can add up to {max_files} file{'s' if max_files != 1 else ''} here. "
                    "Remove one first.",
                    field_errors={str(item_id): [f"Up to {max_files} file(s)."]},
                )
            total = DocumentSubmission.documents.through.objects.filter(
                documentsubmission__request=doc_request
            ).count()
            if total >= MAX_FILES_PER_REQUEST:
                raise FileLimitReached("That is the most files one request can hold.")
            Document.objects.filter(pk=document.pk).update(owner_id=submission.pk)
            before = submission.state
            submission.documents.add(document)
            _settle(submission)
            _record(
                "documents.file.added",
                doc_request,
                submission,
                {"state": before},
                {"state": submission.state},
                request,
                {"document_id": str(document.pk)},
            )
    except Exception:
        _discard(document, "Upload was not attached to a document item")
        raise
    return section(application)


def remove_file(application, *, item_id, document_id, request=None) -> dict:
    """Detach a file from its item (the file itself is kept: nothing is deleted). The file must be
    on that item of the current request."""
    with transaction.atomic():
        doc_request = _lock_request(application)
        try:
            document = Document.objects.filter(
                pk=document_id,
                owner_type=OWNER_TYPE,
                company=application.company,
                status="active",
            ).first()
        except (ValueError, TypeError, ValidationError):
            document = None
        submission = (
            DocumentSubmission.objects.select_for_update()
            .filter(request=doc_request, item_id=str(item_id), documents=document)
            .first()
            if document is not None
            else None
        )
        if submission is None:
            raise NotFound("We could not find that file.")
        if submission.state == "verified":
            raise StateNotAllowed("This document is already verified and cannot be changed.")
        before = submission.state
        submission.documents.remove(document)
        _discard(document, "Removed by the candidate")
        _settle(submission)
        _record(
            "documents.file.removed",
            doc_request,
            submission,
            {"state": before},
            {"state": submission.state},
            request,
            {"document_id": str(document.pk)},
        )
    return section(application)


def save_answer(application, *, item_id: str, value, request=None) -> dict:
    """Save a short answer, date or yes/no straight away. An empty value clears the answer."""
    with transaction.atomic():
        doc_request = _lock_request(application)
        question, submission = _item(doc_request, item_id)
        if question["type"] == common.FILE_TYPE:
            raise ValidationFailed(
                "This item takes a file.", field_errors={str(item_id): ["Upload a file instead."]}
            )
        qid = question["id"]
        empty = value is None or (isinstance(value, str) and not value.strip())
        cleaned = None
        if not empty:
            errors = validate_answers(doc_request.snapshot, {qid: value}, partial=True)
            if qid in errors:
                raise ValidationFailed(
                    "That answer is not valid.",
                    field_errors={qid: error_messages({qid: errors[qid]})[qid]},
                )
            cleaned = clean_answers(doc_request.snapshot, {qid: value}).get(qid)
        before = submission.state
        submission.answer = cleaned
        _settle(submission)
        _record(
            "documents.answer.saved",
            doc_request,
            submission,
            {"state": before},
            {"state": submission.state},
            request,
        )
    return section(application)


def _answers_from_store(doc_request: DocumentRequest) -> tuple[dict, dict]:
    """The answer map built from what is stored (file facts from the ``Document`` rows, never from
    the client) and the per-item file problems the engine cannot see (sniffed type, size)."""
    questions = common.question_map(doc_request.snapshot)
    answers: dict = {}
    problems: dict[str, list[str]] = {}
    rows = doc_request.submissions.prefetch_related("documents")
    for sub in rows:
        question = questions.get(sub.item_id)
        if question is None:
            continue
        if question["type"] == common.FILE_TYPE:
            docs = sorted(sub.documents.all(), key=lambda d: (d.created_at, d.pk))
            if docs:
                answers[sub.item_id] = [
                    {
                        "documentId": str(d.pk),
                        "filename": d.original_filename,
                        "sizeBytes": d.size_bytes,
                    }
                    for d in docs
                ]
            accept, limit, _max_files = common.file_rules(question)
            for d in docs:
                kind = next(
                    (k for k, ctype in storage.CONTENT_TYPES.items() if ctype == d.content_type),
                    None,
                )
                if kind not in accept:
                    problems.setdefault(sub.item_id, []).append("This file type is not allowed.")
                if d.size_bytes > limit:
                    problems.setdefault(sub.item_id, []).append("This file is too large.")
        elif sub.answer is not None:
            answers[sub.item_id] = sub.answer
    return answers, problems


def submit(application, *, request=None) -> dict:
    """Submit the documents: every required item supplied (checked from stored metadata) and
    nothing still flagged for re-upload. Moves the request to ``submitted`` and tells the hiring
    manager (an all-optional request submitted with nothing supplied is verified at once).
    A second submit is ``STATE_NOT_ALLOWED``."""
    with transaction.atomic():
        doc_request = _lock_request(application)
        answers, problems = _answers_from_store(doc_request)
        errors = error_messages(validate_answers(doc_request.snapshot, answers))
        for item_id, messages in problems.items():
            errors.setdefault(item_id, []).extend(messages)
        flagged = doc_request.submissions.filter(state="needs_reupload")
        for sub in flagged:
            errors.setdefault(sub.item_id, []).append(
                "Replace this document, or remove it, before you submit."
            )
        # An all-optional checklist may be submitted empty (nothing is required, so nothing is
        # missing); it is then complete at once (AS-249).
        if errors:
            raise ValidationFailed("Some documents still need attention.", field_errors=errors)
        before = doc_request.state
        doc_request.state = "submitted"
        doc_request.submitted_at = timezone.now()
        doc_request.save()
        record_event(
            event_type="documents.request.submitted",
            company=application.company,
            subject=doc_request,
            payload={
                "application_id": str(application.pk),
                "before": {"state": before},
                "after": {"state": "submitted"},
            },
            request=request,
            source="public",
        )
        _complete_if_nothing_to_review(doc_request, request)
        _notify_submitted(application, doc_request)
    return section(application)


def _complete_if_nothing_to_review(doc_request: DocumentRequest, request) -> None:
    """A request whose items are all optional and none was supplied has nothing for staff to
    verify: it is verified as it is submitted (AS-249). A supplied item goes to review as usual."""
    states = dict(doc_request.submissions.values_list("item_id", "state"))
    if not common.is_complete(doc_request.snapshot, states):
        return
    doc_request.state = "verified"
    doc_request.verified_at = timezone.now()
    doc_request.save()
    record_event(
        event_type="documents.request.verified",
        company=doc_request.application.company,
        subject=doc_request,
        payload={
            "application_id": str(doc_request.application_id),
            "before": {"state": "submitted"},
            "after": {"state": "verified"},
            "reason": "nothing_supplied_all_optional",
        },
        request=request,
        source="public",
    )


def _notify_submitted(application, doc_request: DocumentRequest) -> None:
    from apps.notifications.selectors import users_with_permission
    from apps.notifications.services.notify import notify

    job = application.job_post
    recipients = [job.hiring_manager_id] if job.hiring_manager_id else []
    if not recipients:
        recipients = users_with_permission(application.company_id, "documents.verify", job=job)
    notify(
        company_id=application.company_id,
        user_ids=recipients,
        type="documents.submitted",
        title=f"Documents submitted for {application.number}",
        body=f"{application.candidate.full_name} submitted documents for {job.title}.",
        link=f"/c/{application.company.slug}/applicants/{application.pk}?tab=documents",
        dedupe_key=f"docs-submitted:{doc_request.pk}:{doc_request.submitted_at.isoformat()}",
    )


def own_document(application, document_id) -> Document:
    """A file of this candidate's current request only; anything else is a 404."""
    doc_request = current_for_candidate(application)
    try:
        document = (
            Document.objects.filter(
                pk=document_id,
                owner_type=OWNER_TYPE,
                company=application.company,
                status="active",
            ).first()
            if doc_request
            else None
        )
    except (ValueError, TypeError, ValidationError):
        document = None
    owned = (
        document is not None
        and DocumentSubmission.objects.filter(request=doc_request, documents=document).exists()
    )
    if not owned:
        raise NotFound("We could not find that file.")
    return document


__all__ = [
    "FileLimitReached",
    "own_document",
    "remove_file",
    "save_answer",
    "section",
    "submit",
    "upload_file",
]
