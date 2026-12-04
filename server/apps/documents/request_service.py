"""Requesting documents from a candidate, and cancelling the request (U22, plan "Requesting
documents", H06, H11, I01, J06).

The gate (H06) runs under the application row lock: the candidate is in Interview, the decision
that counts for the job's last configured round is Qualified with a score, and no request is open.
The checklist schema is frozen into the request (``snapshot``); later edits never touch it.
"""

from __future__ import annotations

import copy
import datetime as dt

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.applications.kernel import lock_application, move_stage
from apps.applications.scoping import get_application_for
from apps.companies.models import SenderAddress
from apps.companies.selectors import require_setup_complete
from apps.documents import common, selectors
from apps.documents.models import DocumentRequest, DocumentSubmission
from apps.forms import drafts
from apps.interviews.kernel import last_round_no, latest_decision
from core.errors import Conflict, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event
from core.formatting import fmt_date_long
from core.messaging import send_email

GATE = "GATE_NOT_MET"
REASON_MAX = 500


def gate_reason(application) -> str | None:
    """Why documents cannot be requested now, in plain words; ``None`` when they can. Call under
    the application lock when acting on the answer."""
    if not application.is_open or application.stage != "interview":
        return "Documents can be requested only while the candidate is in the Interview stage."
    job = application.job_post
    round_no = last_round_no(job)
    decision = latest_decision(application.pk, round_no=round_no)
    if decision is None:
        return f"There is no decision yet for the last interview round (round {round_no})."
    if decision.decision != "qualified":
        return "The decision for the last interview round is not Qualified."
    if decision.score is None:
        return "The decision for the last interview round has no score."
    if selectors.open_request(application.pk) is not None:
        return "Documents were already requested from this candidate."
    return None


def eligibility(ctx, application_id) -> dict:
    application = get_application_for(ctx, application_id, need="documents.request")
    reason = gate_reason(application)
    return {"eligible": True} if reason is None else {"eligible": False, "reason": reason}


# --- the request ---


def clean_sender(ctx, sender_id):
    if not sender_id:
        return None
    ok = SenderAddress.objects.filter(
        pk=sender_id, company_id=ctx.company.pk, status="active"
    ).exists()
    if not ok:
        raise ValidationFailed(
            "Choose one of the company's sender addresses.",
            field_errors={"senderId": ["Choose a sender from the list."]},
        )
    return sender_id


def _frozen_schema(job, schema) -> dict:
    """The schema to freeze: the dialog's edited copy, else the job's current checklist."""
    if schema is None:
        checklist = selectors.job_checklist(job)
        if checklist is None or selectors.item_count(checklist.schema) == 0:
            raise ValidationFailed(
                "This job has no document checklist yet. Add one in the job's Documents tab.",
                code="CHECKLIST_MISSING",
                field_errors={"schema": ["The checklist is empty."]},
            )
        schema = checklist.schema
    stored, _notices = drafts.prepare(copy.deepcopy(schema), kind="checklist")
    drafts.require_publishable(stored, kind="checklist")
    if selectors.item_count(stored) == 0:
        raise ValidationFailed(
            "Ask for at least one document.", field_errors={"schema": ["Add at least one item."]}
        )
    return stored


def _due_at(due_date: dt.date | None) -> dt.datetime:
    day = due_date or common.default_due_date()
    if day < common.today_ist():
        raise ValidationFailed(
            "The due date cannot be in the past.",
            field_errors={"dueDate": ["Choose today or a later date."]},
        )
    return common.due_at_for(day)


def create_request(
    ctx,
    application_id,
    *,
    schema=None,
    due_date: dt.date | None = None,
    sender_id=None,
    cc=(),
    bcc=(),
    request=None,
) -> DocumentRequest:
    """Request documents: gate under the row lock, freeze the checklist, create one waiting item per
    checklist question, move the stage to Documents and queue the ``documents_requested`` email."""
    require_setup_complete(ctx.company)
    sender_id = clean_sender(ctx, sender_id)
    with transaction.atomic():
        found = get_application_for(ctx, application_id, need="documents.request")
        application = lock_application(found.pk)
        reason = gate_reason(application)
        if reason is not None:
            raise Conflict(reason, code=GATE)
        job = application.job_post
        snapshot = _frozen_schema(job, schema)
        due_at = _due_at(due_date)
        try:
            with transaction.atomic():
                doc_request = DocumentRequest.objects.create(
                    application=application,
                    snapshot=snapshot,
                    due_at=due_at,
                    sender_id=sender_id,
                    state="sent",
                    requested_by=ctx.actor,
                    created_by=ctx.actor,
                    updated_by=ctx.actor,
                )
        except IntegrityError:  # the one-open-request index: someone else was first
            raise Conflict(
                "Documents were already requested from this candidate.", code=GATE
            ) from None
        questions = common.questions_of(snapshot)
        DocumentSubmission.objects.bulk_create(
            [
                DocumentSubmission(request=doc_request, item_id=q["id"], state="waiting")
                for q in questions
            ]
        )
        move_stage(
            application=application,
            to_stage="documents",
            source="documents.request",
            ctx=ctx,
            request=request,
        )
        candidate = application.candidate
        send_email(
            company_id=ctx.company.pk,
            email_type="documents_requested",
            to=[candidate.email],
            cc=list(cc or ()),
            bcc=list(bcc or ()),
            sender_id=sender_id,
            context={
                "candidate_name": candidate.full_name,
                "job_title": job.title,
                "application_number": application.number,
                "status_link": common.status_link(application),
                "due_date_long": fmt_date_long(due_at),
                "items": [q["label"] for q in questions],
            },
            application_id=application.pk,
            candidate_id=candidate.pk,
            triggered_by=ctx.actor,
            request=request,
        )
        record_event(
            event_type="documents.request.created",
            actor=ctx.actor,
            company=ctx.company,
            subject=doc_request,
            payload={
                "application_id": str(application.pk),
                "before": None,
                "after": {
                    "state": "sent",
                    "due_at": due_at,
                    "items": len(questions),
                    "sender_id": str(sender_id) if sender_id else None,
                },
            },
            request=request,
            source=ctx.source,
        )
    return doc_request


# --- cancel (H11) ---


def get_request_for(ctx, request_id, *, need: str) -> DocumentRequest:
    """A request of an application the user may act on with ``need`` (404 otherwise)."""
    try:
        found = (
            DocumentRequest.objects.select_related("application")
            .filter(pk=request_id, application__company_id=ctx.company.pk)
            .first()
        )
    except (ValueError, TypeError):
        found = None
    if found is None:
        raise NotFound("We could not find that document request.")
    get_application_for(ctx, found.application_id, need=need)
    return found


def cancel_request(ctx, request_id, *, reason: str, request=None) -> DocumentRequest:
    """HR admin cancels an open request (H11): it becomes ``cancelled`` and the stage goes back to
    Interview, which unlocks decision changes. Files stay (nothing is deleted)."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationFailed(
            "Give a reason for cancelling.", field_errors={"reason": ["This is required."]}
        )
    if len(reason) > REASON_MAX:
        raise ValidationFailed(
            f"Use {REASON_MAX} characters or fewer.",
            field_errors={"reason": [f"Use {REASON_MAX} characters or fewer."]},
        )
    with transaction.atomic():
        found = get_request_for(ctx, request_id, need="documents.cancel")
        application = lock_application(found.application_id)
        doc_request = DocumentRequest.objects.select_for_update().get(pk=found.pk)
        if doc_request.state not in ("sent", "submitted", "sent_back"):
            raise StateNotAllowed("Only a request that is still open can be cancelled.")
        before = doc_request.state
        doc_request.state = "cancelled"
        doc_request.cancel_reason = reason
        doc_request.cancelled_at = timezone.now()
        doc_request.cancelled_by = ctx.actor
        doc_request.updated_by = ctx.actor
        doc_request.save()
        if application.is_open:
            move_stage(
                application=application,
                to_stage="interview",
                source="documents.cancel",
                ctx=ctx,
                reason=reason,
                request=request,
            )
        elif application.stage == "rejected" and application.stage_before_rejection == "documents":
            # A closed application keeps its stage (the kernel moves nothing from there), but a
            # later restore must land in Interview, where a new request can be made.
            application.stage_before_rejection = "interview"
            application.save(update_fields=["stage_before_rejection", "updated_at"])
        record_event(
            event_type="documents.request.cancelled",
            actor=ctx.actor,
            company=ctx.company,
            subject=doc_request,
            payload={
                "application_id": str(application.pk),
                "before": {"state": before},
                "after": {"state": "cancelled"},
                "reason": reason,
            },
            request=request,
            source=ctx.source,
        )
    return doc_request
