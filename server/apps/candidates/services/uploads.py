"""Files uploaded on the public apply form (F13, CONTRACTS 4.12).

A file is stored at once, as a *pending* ``Document`` (``owner_type="application.pending"``, no
owner, the job's company) plus a ``PendingUpload`` row that records which verified email, job and
question it was uploaded for. The browser only ever holds the upload id.

At submit ``resolve_file_answers`` accepts an upload id only if the row matches the same email hash,
job and question, and takes the file's name, size and type from the stored record: what the browser
claims about a file is never used. The rules (resume = PDF up to 5 MB; other file questions = their
``accept`` and ``maxSizeMb``) are applied at upload from the question and again at submit from the
stored metadata.
"""

from __future__ import annotations

from typing import Any

import structlog
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from apps.candidates.models import PendingUpload
from core.errors import ValidationFailed
from core.models import Document
from core.storage import CONTENT_TYPES, put_file

log = structlog.get_logger("hrms.candidates.uploads")

OWNER_TYPE = "application.pending"
RESUME_KINDS = {"pdf"}
RESUME_MAX_MB = 5
DEFAULT_MAX_MB = 5
MAX_PENDING_PER_SESSION = 20  # per verified email and job: stops a loop from filling the database
UPLOAD_BODY_LIMIT = (
    11 * 1024 * 1024
)  # largest allowed file is 10 MB (FILE_MAX_MB_LIMIT) + form data
MB = 1024 * 1024
_KIND_BY_CONTENT_TYPE = {ctype: kind for kind, ctype in CONTENT_TYPES.items()}


def questions_of(schema: dict) -> dict[str, dict]:
    return {q["id"]: q for s in schema.get("sections", []) for q in s.get("items", [])}


def file_rules(question: dict) -> tuple[set[str], int]:
    """``(allowed kinds, max bytes)`` for a file question. The resume is always a PDF up to 5 MB
    (F13); other file questions use their own ``accept`` and ``maxSizeMb``."""
    validation = question.get("validation") or {}
    if question.get("system") == "resume":
        return set(RESUME_KINDS), RESUME_MAX_MB * MB
    accept = validation.get("accept") or ["pdf", "jpg", "png", "docx", "xlsx"]
    max_mb = validation.get("maxSizeMb") or DEFAULT_MAX_MB
    return set(accept), int(max_mb * MB)


def store_upload(*, job, schema: dict, question_id: str, uploaded_file, email_hash: str, request):
    """Validate and store one uploaded file; returns the pending ``Document``."""
    question = questions_of(schema).get(question_id or "")
    if question is None or question.get("type") != "file":
        raise ValidationFailed(
            "That is not a file question on this form.",
            field_errors={"questionId": ["Choose a file question from the form."]},
        )
    if uploaded_file is None:
        raise ValidationFailed(
            "Choose a file to upload.", field_errors={"file": ["Choose a file to upload."]}
        )
    allowed, max_bytes = file_rules(question)
    if uploaded_file.size > max_bytes:
        # refused before the bytes are read into memory
        raise ValidationFailed(
            f"That file is larger than the {max_bytes // MB} MB limit.",
            code="FILE_TOO_LARGE",
            field_errors={"file": [f"That file is larger than the {max_bytes // MB} MB limit."]},
        )
    if PendingUpload.objects.filter(email_hash=email_hash, job_id=job.pk).count() >= (
        MAX_PENDING_PER_SESSION
    ):
        raise ValidationFailed(
            "You have uploaded too many files for this application.", code="TOO_MANY_FILES"
        )
    data = uploaded_file.read(max_bytes + 1)
    with transaction.atomic():  # no stored file without its session link
        document = put_file(
            data=data,
            filename=uploaded_file.name or "file",
            allowed=allowed,  # type: ignore[arg-type]
            max_bytes=max_bytes,
            owner_type=OWNER_TYPE,
            owner_id=None,
            company=job.company,
            kind="resume" if question.get("system") == "resume" else "answer",
            actor=None,
            request=request,
        )
        PendingUpload.objects.create(
            document=document, email_hash=email_hash, job_id=job.pk, question_id=question_id
        )
    return document


def _kind_of(document: Document) -> str | None:
    return _KIND_BY_CONTENT_TYPE.get(document.content_type)


def resolve_file_answers(
    *, schema: dict, answers: dict[str, Any], email_hash: str, job
) -> tuple[dict[str, Any], dict[str, list[Document]]]:
    """Replace every file answer by what the stored records say.

    Returns ``(answers, documents)``: ``answers`` has each file question's value rewritten to
    ``[{"uploadId", "filename", "sizeBytes"}]`` taken from the stored ``Document`` (so the engine
    checks type and size on trusted values) and ``documents`` maps question id to the pending
    ``Document`` rows. An id that is unknown, belongs to another session, job or question, or is
    already attached fails with ``VALIDATION_ERROR`` on that question (never says which).
    """
    questions = questions_of(schema)
    out = dict(answers)
    documents: dict[str, list[Document]] = {}
    errors: dict[str, list[str]] = {}
    for qid, question in questions.items():
        if question.get("type") != "file" or qid not in out:
            continue
        raw = out[qid]
        if not isinstance(raw, list):
            continue  # the engine reports it as invalid
        ids: list[str] = []
        for item in raw:
            upload_id = item.get("uploadId") if isinstance(item, dict) else None
            if not isinstance(upload_id, str):
                ids = []
                break
            ids.append(upload_id)
        if not ids and raw:
            continue  # malformed entries: the engine reports them
        rows = _pending_rows(ids, email_hash=email_hash, job_id=job.pk, question_id=qid)
        if rows is None:
            errors[qid] = ["Upload this file again."]
            continue
        allowed, max_bytes = file_rules(question)
        refs, docs = [], []
        for upload_id in ids:
            document = rows[upload_id]
            # type and size from the stored record, against the question's rules
            if _kind_of(document) not in allowed:
                errors[qid] = [
                    f"This file type is not allowed. Upload: {', '.join(sorted(allowed))}."
                ]
                break
            if document.size_bytes > max_bytes:
                errors[qid] = [f"That file is larger than the {max_bytes // MB} MB limit."]
                break
            refs.append(
                {
                    "uploadId": upload_id,
                    "filename": document.original_filename,
                    "sizeBytes": document.size_bytes,
                }
            )
            docs.append(document)
        else:
            out[qid] = refs
            documents[qid] = docs
    if errors:
        raise ValidationFailed("Some files need attention.", field_errors=errors)
    return out, documents


def _pending_rows(ids: list[str], *, email_hash: str, job_id, question_id: str):
    """``{upload_id: Document}`` when every id is a pending upload of this session, job and
    question; ``None`` otherwise."""
    if len(set(ids)) != len(ids):
        return None
    found: dict[str, Document] = {}
    for upload_id in ids:
        try:
            row = (
                PendingUpload.objects.select_related("document")
                .filter(
                    document_id=upload_id,
                    email_hash=email_hash,
                    job_id=job_id,
                    question_id=question_id,
                )
                .first()
            )
        except (ValueError, TypeError, DjangoValidationError):  # not a UUID
            return None
        if row is None or row.document.owner_id is not None:
            return None
        found[upload_id] = row.document
    return found


def forget_uploads(documents: list[Document]) -> None:
    """The files are attached to an application now: the session link is no longer needed."""
    PendingUpload.objects.filter(document__in=[d.pk for d in documents]).delete()
