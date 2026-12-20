"""Staff review of a submitted request (U22, plan "Verifying documents").

Each item is set to ``verified`` or ``needs_reupload`` (reason required). Only a ``submitted``
request is reviewed, and only an ``uploaded`` item. "Send back" emails one
``documents_reupload`` message listing every item that needs re-upload and moves the request to
``sent_back``. When every required item and every optional item the candidate supplied is verified
the request becomes ``verified`` (I02: read-only for the candidate; AS-249).
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.applications.kernel import lock_application
from apps.applications.scoping import get_application_for
from apps.documents import common, request_service
from apps.documents.models import DocumentRequest, DocumentSubmission
from apps.masters import selectors as masters
from core.errors import NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event
from core.messaging import send_email

REASON_MAX = 500


def _submission_and_request(ctx, submission_id, *, need: str):
    try:
        found = (
            DocumentSubmission.objects.select_related("request__application")
            .filter(pk=submission_id, request__application__company_id=ctx.company.pk)
            .first()
        )
    except (ValueError, TypeError):
        found = None
    if found is None:
        raise NotFound("We could not find that document.")
    get_application_for(ctx, found.request.application_id, need=need)
    return found


def get_submission_for(ctx, submission_id, *, need: str) -> DocumentSubmission:
    """A submission of an application the user may act on with ``need`` (404 otherwise)."""
    return _submission_and_request(ctx, submission_id, need=need)


def _require_open(application) -> None:
    if not application.is_open:
        raise StateNotAllowed(
            "This application is closed, so its documents can no longer be reviewed."
        )


def _lock(found: DocumentSubmission):
    """Lock in the order the other writers use: application, request, item."""
    application = lock_application(found.request.application_id)
    _require_open(application)
    doc_request = DocumentRequest.objects.select_for_update().get(pk=found.request_id)
    submission = DocumentSubmission.objects.select_for_update().get(pk=found.pk)
    return doc_request, submission


def _require_reviewable(doc_request: DocumentRequest) -> None:
    if doc_request.state != "submitted":
        raise StateNotAllowed(
            "The candidate has not submitted the documents yet, or they were already reviewed "
            "and sent back."
        )


def _record(ctx, event_type, doc_request, submission, before, after, request, extra=None):
    record_event(
        event_type=event_type,
        actor=ctx.actor,
        company=ctx.company,
        subject=doc_request,
        payload={
            "application_id": str(doc_request.application_id),
            "submission_id": str(submission.pk) if submission else None,
            "item_id": submission.item_id if submission else None,
            "before": before,
            "after": after,
            **(extra or {}),
        },
        request=request,
        source=ctx.source,
    )


def _is_complete(doc_request: DocumentRequest) -> bool:
    """Every required item verified and every supplied optional item verified (AS-249)."""
    states = dict(doc_request.submissions.values_list("item_id", "state"))
    return common.is_complete(doc_request.snapshot, states)


def verify_item(ctx, submission_id, *, request=None) -> DocumentRequest:
    with transaction.atomic():
        found = _submission_and_request(ctx, submission_id, need="documents.verify")
        doc_request, submission = _lock(found)
        _require_reviewable(doc_request)
        if submission.state != "uploaded":
            raise StateNotAllowed("Only an uploaded item can be verified.")
        now = timezone.now()
        submission.state = "verified"
        submission.reason = ""
        submission.verified_by = ctx.actor
        submission.verified_at = now
        submission.updated_by = ctx.actor
        submission.save()
        _record(
            ctx,
            "documents.item.verified",
            doc_request,
            submission,
            {"state": "uploaded"},
            {"state": "verified"},
            request,
        )
        if _is_complete(doc_request):
            doc_request.state = "verified"
            doc_request.verified_at = now
            doc_request.updated_by = ctx.actor
            doc_request.save()
            _record(
                ctx,
                "documents.request.verified",
                doc_request,
                None,
                {"state": "submitted"},
                {"state": "verified"},
                request,
            )
    return doc_request


def send_back_item(ctx, submission_id, *, reason: str, request=None) -> DocumentRequest:
    reason = " ".join((reason or "").split())  # one line, like every other reason (U54)
    if not reason:
        raise ValidationFailed(
            "Tell the candidate what to fix.", field_errors={"reason": ["This is required."]}
        )
    if len(reason) > REASON_MAX:
        raise ValidationFailed(
            f"Use {REASON_MAX} characters or fewer.",
            field_errors={"reason": [f"Use {REASON_MAX} characters or fewer."]},
        )
    with transaction.atomic():
        found = _submission_and_request(ctx, submission_id, need="documents.verify")
        doc_request, submission = _lock(found)
        _require_reviewable(doc_request)
        if submission.state != "uploaded":
            raise StateNotAllowed("Only an uploaded item can be marked as needing a re-upload.")
        submission.state = "needs_reupload"
        submission.reason = reason
        submission.updated_by = ctx.actor
        submission.save()
        _record(
            ctx,
            "documents.item.needs_reupload",
            doc_request,
            submission,
            {"state": "uploaded"},
            {"state": "needs_reupload"},
            request,
            {
                "reason": reason,
                "reason_source": masters.reason_source(ctx.company, "document_reupload", reason),
            },
        )
    return doc_request


def return_request(
    ctx, request_id, *, sender_id=None, cc=(), bcc=(), request=None
) -> DocumentRequest:
    """One email listing every item that needs re-upload, with its reason."""
    from apps.companies.selectors import require_setup_complete

    require_setup_complete(ctx.company)
    sender_id = request_service.clean_sender(ctx, sender_id) or None
    with transaction.atomic():
        found = request_service.get_request_for(ctx, request_id, need="documents.verify")
        application = lock_application(found.application_id)
        _require_open(application)
        doc_request = DocumentRequest.objects.select_for_update().get(pk=found.pk)
        _require_reviewable(doc_request)
        questions = common.question_map(doc_request.snapshot)
        flagged = [
            s
            for s in doc_request.submissions.filter(state="needs_reupload").order_by(
                "created_at", "id"
            )
        ]
        if not flagged:
            raise StateNotAllowed("Mark at least one item as needing a re-upload first.")
        items = [
            {"label": (questions.get(s.item_id) or {}).get("label", ""), "reason": s.reason}
            for s in flagged
        ]
        candidate = application.candidate
        send_email(
            company_id=ctx.company.pk,
            email_type="documents_reupload",
            to=[candidate.email],
            cc=list(cc or ()),
            bcc=list(bcc or ()),
            sender_id=sender_id or doc_request.sender_id,
            context={
                "candidate_name": candidate.full_name,
                "job_title": application.job_post.title,
                "application_number": application.number,
                "status_link": common.status_link(application),
                "items": items,
            },
            application_id=application.pk,
            candidate_id=candidate.pk,
            triggered_by=ctx.actor,
            request=request,
        )
        doc_request.state = "sent_back"
        doc_request.sent_back_at = timezone.now()
        doc_request.updated_by = ctx.actor
        doc_request.save()
        _record(
            ctx,
            "documents.request.sent_back",
            doc_request,
            None,
            {"state": "submitted"},
            {"state": "sent_back"},
            request,
            {"items": len(items)},
        )
    return doc_request
