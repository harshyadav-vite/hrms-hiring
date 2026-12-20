"""Application stage machine and ``create_application`` (CONTRACTS 5.2 and 5.4).

Every change of ``Application.stage`` goes through ``move_stage``. It checks the transition table
and the *source* (who may cause the move), keeps ``is_open`` / ``stage_before_rejection`` /
``withdrawn_at`` right, writes the append-only ``StageMove`` and the audit event. It does **not**
check gates (documents verified, decision qualified...): the caller does that under the same row
lock (``lock_application``) before calling it.

Typical caller::

    with transaction.atomic():
        application = lock_application(application_id)
        # ...gate checks for this move...
        move_stage(application=application, to_stage="documents",
                   source="documents.request", ctx=ctx, request=request)

``move_stage`` locks and re-reads the row itself, so a stale instance can never move twice: a
repeated identical call finds the application already there and raises ``ALREADY_IN_STAGE``
(runs-twice safe), with one ``StageMove`` only.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.applications.models import (
    CLOSED_STAGES,
    CORE_STAGES,
    CUSTOM_PREFIX,
    TERMINAL_STAGES,
    Answer,
    Application,
    StageMove,
)
from apps.forms.models import FormVersion
from apps.jobs.kernel import increment_hired_count
from core.crypto import new_token, token_hash
from core.errors import Conflict, NotFound, ValidationFailed
from core.events import record_event
from core.models import Document
from core.sequences import application_number, ist_today
from core.storage import attach

__all__ = [
    "CANDIDATE_LABELS",
    "CLOSED_STAGES",
    "CORE_STAGES",
    "TERMINAL_STAGES",
    "allowed_source",
    "candidate_label",
    "create_application",
    "is_custom_stage",
    "lock_application",
    "move_stage",
    "rotate_status_token",
]

CANDIDATE_LABELS = {
    "applied": "Received",
    "screening": "Under review",
    "shortlisted": "Under review",
    "custom": "Under review",
    "interview": "Interview",
    "documents": "Documents requested",
    "offer": "Offer letter",
    "hired": "Hired",
    "rejected": "Not selected",
    "withdrawn": "Withdrawn",
    "offer_declined": "Offer declined",
}

PRE_INTERVIEW_STAGES = frozenset({"applied", "screening", "shortlisted"})

# (from, to) -> the one source that may cause it. Moves among applied / screening / shortlisted /
# custom:*, to interview from shortlisted or custom:*, to rejected, to withdrawn and the restore
# are rules, not table rows: see ``allowed_source``.
FIXED_TRANSITIONS: dict[tuple[str, str], str] = {
    ("interview", "documents"): "documents.request",
    ("documents", "interview"): "documents.cancel",
    ("documents", "offer"): "offers.release",
    ("offer", "documents"): "offers.withdraw",
    ("offer", "hired"): "offers.accept",
    ("offer", "offer_declined"): "offers.decline",
}


def is_custom_stage(stage: str) -> bool:
    return stage.startswith(CUSTOM_PREFIX)


def _custom_id(stage: str) -> uuid.UUID | None:
    if not is_custom_stage(stage):
        return None
    try:
        return uuid.UUID(stage[len(CUSTOM_PREFIX) :])
    except ValueError:
        return None


def _is_known_stage(stage: str) -> bool:
    return stage in CORE_STAGES or _custom_id(stage) is not None


def _pre_interview(stage: str) -> bool:
    return stage in PRE_INTERVIEW_STAGES or is_custom_stage(stage)


def allowed_source(from_stage: str, to_stage: str, stage_before_rejection: str = "") -> str | None:
    """The ``source`` that may cause ``from_stage -> to_stage``, or ``None`` if the transition does
    not exist (CONTRACTS 5.2). Terminal stages have no way out; a rejected application can only go
    back to ``stage_before_rejection``."""
    if from_stage == to_stage or not _is_known_stage(from_stage) or not _is_known_stage(to_stage):
        return None
    if from_stage in TERMINAL_STAGES:
        return None
    if from_stage == "rejected":
        return "restore" if stage_before_rejection and to_stage == stage_before_rejection else None
    if to_stage == "rejected":
        return "manual"
    if to_stage == "withdrawn":
        return "candidate.withdraw"
    if _pre_interview(from_stage) and _pre_interview(to_stage):
        return "manual"
    if to_stage == "interview" and (from_stage == "shortlisted" or is_custom_stage(from_stage)):
        return "interviews.schedule"  # AS-13
    return FIXED_TRANSITIONS.get((from_stage, to_stage))


def candidate_label(stage: str) -> str:
    """What the candidate sees for ``stage`` (never the internal key). A custom sub-stage shows its
    own ``candidate_label`` (default "Under review")."""
    if stage in CANDIDATE_LABELS:
        return CANDIDATE_LABELS[stage]
    custom_id = _custom_id(stage)
    if custom_id is not None:
        from apps.stages.models import PipelineStage

        label = PipelineStage.objects.filter(pk=custom_id).values_list("candidate_label", flat=True)
        return next(iter(label), "") or CANDIDATE_LABELS["custom"]
    return CANDIDATE_LABELS["custom"]


def _require_atomic() -> None:
    if not connection.in_atomic_block:
        raise RuntimeError("This must run inside transaction.atomic() (it relies on row locks).")


def lock_application(application_id) -> Application:
    """``select_for_update`` the application. Call inside ``atomic()``, before gate checks."""
    _require_atomic()
    try:
        return Application.objects.select_for_update().get(pk=application_id)
    except Application.DoesNotExist:
        raise NotFound("We could not find that application.") from None


def _refuse(detail: str, code: str = "STAGE_TRANSITION_NOT_ALLOWED") -> Conflict:
    return Conflict(detail, code=code)


def move_stage(
    *,
    application: Application,
    to_stage: str,
    source: str,
    ctx,
    reason: str = "",
    request=None,
    rejection_reason=None,
    reason_source: str = "",
) -> StageMove:
    """Move ``application`` to ``to_stage``. See the module docstring and CONTRACTS 5.2.

    ``rejection_reason`` (an optional ``masters.RejectionReason``) is stored on the application
    when rejecting and cleared when restoring. ``reason_source`` (``"list"`` or ``"other"``, from
    ``masters.selectors.reason_source``) is copied into the event when the reason came from a
    reason list (U54). Errors (all 409 unless noted):
    ``ALREADY_IN_STAGE``, ``STAGE_TRANSITION_NOT_ALLOWED`` (no such transition, wrong source,
    unknown / inactive / other-company custom stage, or one that is not in the job's stage
    template), ``ALREADY_APPLIED`` (a restore while the
    candidate has a new open application for the job), ``VALIDATION_ERROR`` 400 (reason missing
    for reject / restore; ``rejection_reason`` of another company or inactive), ``NOT_FOUND``
    (application of another company).
    """
    _require_atomic()
    reason = (reason or "").strip()
    app = lock_application(application.pk)
    if ctx.company.pk != app.company_id:
        raise NotFound("We could not find that application.")

    from_stage = app.stage
    if not _is_known_stage(to_stage):
        raise _refuse("That is not a stage an application can be moved to.")
    if to_stage == from_stage:
        raise _refuse("The application is already in that stage.", code="ALREADY_IN_STAGE")
    required = allowed_source(from_stage, to_stage, app.stage_before_rejection)
    if required is None or required != source:
        raise _refuse(f"An application cannot be moved from {from_stage} to {to_stage} this way.")
    if (to_stage == "rejected" or source == "restore") and not reason:
        raise ValidationFailed(
            "A reason is required.", field_errors={"reason": ["Enter the reason."]}
        )
    custom_id = _custom_id(to_stage)
    if custom_id is not None:
        from apps.stages.models import PipelineStage

        # Same locks the stage and template services take (stage row, the company's templates in
        # pk order, the job row), so a move cannot race a deactivation of the stage or an edit that
        # drops it from the template: whichever commits second sees the other (U23 review M1).
        stage_row = (
            PipelineStage.objects.select_for_update(no_key=True)
            .filter(pk=custom_id, company_id=app.company_id)
            .first()
        )
        if source != "restore":
            from apps.jobs.models import JobPost
            from apps.stages.models import StageTemplate

            list(
                StageTemplate.objects.select_for_update(no_key=True)
                .filter(company_id=app.company_id)
                .order_by("pk")
            )
            app.job_post = (
                JobPost.objects.select_for_update(no_key=True, of=("self",))
                .select_related("company", "stage_template")
                .get(pk=app.job_post_id)
            )
        # A restore goes back to where the candidate was, even if that sub-stage is off now.
        if stage_row is None or (not stage_row.active and source != "restore"):
            raise _refuse("That custom stage does not exist or is switched off.")
        if source != "restore":
            from apps.stages.selectors import custom_keys_allowed

            if to_stage not in custom_keys_allowed(app.job_post):  # H01: this job's template
                raise _refuse("That custom stage is not part of this job's pipeline.")

    if to_stage == "rejected" and rejection_reason is not None:
        if rejection_reason.company_id != app.company_id or rejection_reason.status != "active":
            raise ValidationFailed(
                "Choose one of the active rejection reasons.",
                field_errors={"rejectionReason": ["Choose an active rejection reason."]},
            )
    now = timezone.now()
    app.stage = to_stage
    app.is_open = to_stage not in CLOSED_STAGES
    if to_stage == "rejected":
        app.stage_before_rejection = from_stage
        app.rejection_reason = rejection_reason
    elif source == "restore":
        app.stage_before_rejection = ""
        app.rejection_reason = None
    if to_stage == "withdrawn":
        app.withdrawn_at = now
    app.updated_by = ctx.actor
    try:
        with transaction.atomic():  # a savepoint: a refused save leaves the row untouched
            app.save(
                update_fields=[
                    "stage",
                    "is_open",
                    "stage_before_rejection",
                    "rejection_reason",
                    "withdrawn_at",
                    "updated_by",
                    "updated_at",
                ]
            )
    except IntegrityError as exc:
        if _already_applied(exc):  # restoring would give the candidate two open applications
            raise Conflict(
                "The candidate has applied for this job again, so this application cannot be "
                "brought back while the new one is open.",
                code="ALREADY_APPLIED",
            ) from exc
        raise
    if to_stage == "hired":
        increment_hired_count(app.job_post_id)

    move = StageMove.objects.create(
        application=app,
        from_stage=from_stage,
        to_stage=to_stage,
        source=source,
        reason=reason,
        actor=ctx.actor,
        created_by=ctx.actor,
    )
    payload: dict[str, Any] = {
        "before": {"stage": from_stage},
        "after": {"stage": to_stage},
        "source": source,
        "reason": reason,
    }
    if rejection_reason is not None:
        payload["rejectionReasonId"] = str(rejection_reason.pk)
    if reason_source:
        payload["reason_source"] = reason_source
    record_event(
        event_type="applications.application.stage_changed",
        actor=ctx.actor,
        company=ctx.company,
        subject=app,
        payload=payload,
        request=request,
        source=ctx.source,
    )
    for name in (
        "stage",
        "is_open",
        "stage_before_rejection",
        "rejection_reason",
        "withdrawn_at",
        "updated_by",
        "updated_at",
    ):  # keep the caller's instance in step with the row
        setattr(application, name, getattr(app, name))
    return move


# --- status link token ---


def rotate_status_token(application: Application) -> str:
    """Issue a new status-link token, invalidating the previous link. Returns the raw token (shown
    once: only its keyed hash is stored). Call inside ``atomic()``."""
    _require_atomic()
    raw = new_token()
    app = lock_application(application.pk)
    app.status_token_hash = token_hash(raw)
    app.status_token_enc = raw
    app.save(update_fields=["status_token_hash", "status_token_enc", "updated_at"])
    application.status_token_hash = app.status_token_hash
    application.updated_at = app.updated_at
    return raw


# --- create_application ---


def _question_map(schema: dict) -> dict[str, dict]:
    return {q["id"]: q for section in schema.get("sections", []) for q in section.get("items", [])}


def _is_sensitive(question: dict) -> bool:
    return question.get("type") == "compensation" or question.get("pii") == "sensitive_pii"  # F12


def _already_applied(exc: IntegrityError) -> bool:
    diag = getattr(exc.__cause__, "diag", None)
    name = getattr(diag, "constraint_name", None) or str(exc)
    return "application_one_open_per_job_candidate" in name


def create_application(
    *,
    job_post,
    candidate,
    form_version,
    answers: dict[str, Any],
    documents: dict[str, Iterable],
    submitted_ip: str | None,
    knockout_flags: list,
    ctx,
) -> Application:
    """Create the application a candidate has just submitted (CONTRACTS 5.4).

    Call inside ``atomic()`` with the job row already locked and every public-submit check done
    (job accepting, blacklist, validation, G01 re-apply rules). Here:

    * number ``<COMPANY>-<DEPT>-<YYYY>-<NNNN>`` (D06) under the sequence row lock;
    * stage ``applied``; ``is_open``; ``dedupe_key`` = candidate id while the job's
      ``one_application_per_email`` is ON (then a second open application of the same candidate
      to the same job is ``ALREADY_APPLIED`` 409; with it OFF several are allowed);
    * one ``Answer`` per question id in ``answers`` and ``documents``: compensation / sensitive
      answers are encrypted into ``value_enc`` with ``value`` NULL (F12); a file question's value is
      ``[{"documentId", "filename", "sizeBytes"}]`` built from ``documents[question_id]`` (document
      ids from ``core.storage.put_file``), attached to the application (owner type
      ``application.resume`` for ``qresume``, else ``application.file``);
    * the form version is marked ``used`` (frozen from now on);
    * ``StageMove(source="candidate.submit")`` and event ``applications.application.submitted``;
    * a status-link token: the returned instance carries ``raw_status_token`` once;
      ``apps.candidates.kernel.issue_status_token`` hands it out.
    """
    _require_atomic()
    company = job_post.company
    if ctx.company.pk != company.pk:
        raise NotFound("We could not find that job.")
    if form_version.form.job_post_id != job_post.pk:
        raise ValidationFailed("That form does not belong to this job.")
    questions = _question_map(form_version.schema)
    documents = {qid: list(ids) for qid, ids in (documents or {}).items()}
    unknown = sorted((set(answers) | set(documents)) - set(questions))
    if unknown:
        raise ValidationFailed(
            "Some answers do not match the form.",
            field_errors={qid: ["This question is not on the form."] for qid in unknown},
        )

    now = timezone.now()
    raw_token = new_token()
    try:
        with transaction.atomic():  # a savepoint: a refused insert gives its number back
            number = application_number(
                company_code=company.code,
                dept_code=job_post.department.code,
                on=ist_today(),
            )
            application = Application.objects.create(
                company=company,
                number=number,
                job_post=job_post,
                candidate=candidate,
                form_version=form_version,
                stage="applied",
                status_token_hash=token_hash(raw_token),
                status_token_enc=raw_token,
                submitted_at=now,
                submitted_ip=submitted_ip or None,
                declaration_at=now,
                knockout_flags=list(knockout_flags or []),
                is_open=True,
                dedupe_key=candidate.pk if job_post.one_application_per_email else None,
                created_by=ctx.actor,
            )
    except IntegrityError as exc:
        if _already_applied(exc):
            raise Conflict(
                "You have already applied for this job.", code="ALREADY_APPLIED"
            ) from exc
        raise

    rows: list[Answer] = []
    for qid, ids in documents.items():
        owner_type = "application.resume" if qid == "qresume" else "application.file"
        attach(ids, owner_type=owner_type, owner_id=application.pk, company=company)
        files = {d.pk: d for d in Document.objects.filter(pk__in=ids)}
        value = [
            {
                "documentId": str(i),
                "filename": files[i].original_filename,
                "sizeBytes": files[i].size_bytes,
            }
            for i in dict.fromkeys(ids)
        ]
        row = Answer(application=application, question_id=qid, created_by=ctx.actor)
        row.set_value(value, sensitive=_is_sensitive(questions[qid]))
        rows.append(row)
    for qid, value in answers.items():
        if qid in documents:
            continue
        row = Answer(application=application, question_id=qid, created_by=ctx.actor)
        row.set_value(value, sensitive=_is_sensitive(questions[qid]))
        rows.append(row)
    Answer.objects.bulk_create(rows)

    FormVersion.mark_used(form_version.pk)
    StageMove.objects.create(
        application=application,
        from_stage="",
        to_stage="applied",
        source="candidate.submit",
        actor=None,
        created_by=ctx.actor,
    )
    record_event(
        event_type="applications.application.submitted",
        actor=ctx.actor,
        company=company,
        subject=application,
        payload={
            "number": application.number,
            "jobPostId": str(job_post.pk),
            "candidateId": str(candidate.pk),
            "knockoutFlags": len(application.knockout_flags),
            "ip": submitted_ip,
        },
        source=ctx.source,
    )
    application.raw_status_token = raw_token  # type: ignore[attr-defined]
    return application
