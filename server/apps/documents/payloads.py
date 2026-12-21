"""Wire shapes of the document request: the staff view and the candidate's status section.

The staff payload names who asked and who verified. The candidate payload (``public_*``) lists every
field explicitly and never carries staff names, verifier ids, decisions or internal ids beyond the
request, item and document ids (CONTRACTS section 6).
"""

from __future__ import annotations

from apps.documents import common
from apps.documents.models import DocumentRequest

PUBLIC_STATES = ("sent", "submitted", "sent_back", "verified")


def _files(submission) -> list:
    return sorted(submission.documents.all(), key=lambda d: (d.created_at, d.pk))


def _submissions(doc_request: DocumentRequest) -> dict:
    rows = doc_request.submissions.prefetch_related("documents").select_related("verified_by")
    return {s.item_id: s for s in rows}


def staff_request_payload(doc_request: DocumentRequest) -> dict:
    by_item = _submissions(doc_request)
    items = []
    for q in common.questions_of(doc_request.snapshot):
        sub = by_item.get(q["id"])
        if sub is None:
            continue
        items.append(
            {
                "submission_id": str(sub.pk),
                "item_id": q["id"],
                "label": q["label"],
                "type": q["type"],
                "required": bool(q.get("required")),
                "state": sub.state,
                "reason": sub.reason,
                "files": [
                    {
                        "document_id": str(d.pk),
                        "filename": d.original_filename,
                        "content_type": d.content_type,
                        "size_bytes": d.size_bytes,
                    }
                    for d in _files(sub)
                ],
                "answer": sub.answer,
                "verified_by": sub.verified_by.full_name if sub.verified_by_id else None,
                "verified_at": sub.verified_at,
            }
        )
    return {
        "id": str(doc_request.pk),
        "state": doc_request.state,
        "due_date": common.due_date_of(doc_request.due_at).isoformat(),
        "overdue": common.is_overdue(doc_request),
        "requested_by": doc_request.requested_by.full_name,
        "requested_at": doc_request.created_at,
        "submitted_at": doc_request.submitted_at,
        "verified_at": doc_request.verified_at,
        "sent_back_at": doc_request.sent_back_at,
        "schema": doc_request.snapshot,
        "items": items,
    }


def staff_current_payload(doc_request: DocumentRequest | None) -> dict:
    return {"request": staff_request_payload(doc_request) if doc_request else None}


# --- the candidate's section ---


def public_documents_payload(
    doc_request: DocumentRequest | None, *, company_active: bool
) -> dict | None:
    """The ``documents`` status section; ``None`` when there is no request or it was cancelled."""
    if doc_request is None or doc_request.state not in PUBLIC_STATES:
        return None
    by_item = _submissions(doc_request)
    answers: dict = {}
    item_status: dict = {}
    for q in common.questions_of(doc_request.snapshot):
        sub = by_item.get(q["id"])
        if sub is None:
            continue
        status: dict = {"state": sub.state}
        if sub.state == "needs_reupload" and sub.reason:
            status["reason"] = sub.reason
        item_status[q["id"]] = status
        if q["type"] == common.FILE_TYPE:
            files = _files(sub)
            if files:
                answers[q["id"]] = [
                    {
                        "documentId": str(d.pk),
                        "filename": d.original_filename,
                        "sizeBytes": d.size_bytes,
                    }
                    for d in files
                ]
        elif sub.answer is not None:
            answers[q["id"]] = sub.answer
    # an inactive company refuses candidate writes (AS-281): no upload or Submit button
    can_edit = doc_request.state in common.OPEN_FOR_CANDIDATE and company_active
    return {
        "requestId": str(doc_request.pk),
        "state": doc_request.state,
        "dueDate": common.due_date_of(doc_request.due_at).isoformat(),
        "overdue": common.is_overdue(doc_request),
        "canEdit": can_edit,
        "canSubmit": can_edit and _can_submit(doc_request, item_status),
        "schema": doc_request.snapshot,
        "answers": answers,
        "itemStatus": item_status,
    }


def _can_submit(doc_request: DocumentRequest, item_status: dict) -> bool:
    """Cheap hint for the Submit button: nothing waiting on a required item, nothing flagged. An
    all-optional checklist may be submitted empty (AS-249)."""
    for q in common.questions_of(doc_request.snapshot):
        state = (item_status.get(q["id"]) or {}).get("state", "waiting")
        if state == "needs_reupload":
            return False
        if state == "waiting" and q.get("required"):
            return False
    return True
