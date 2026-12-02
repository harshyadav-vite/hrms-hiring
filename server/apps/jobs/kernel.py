"""Job post state machine (CONTRACTS 5.2, plan "Review and publishing").

::

    draft -> in_review            submit_review   all job_readiness checks pass, else JOB_NOT_READY
    in_review -> approved         approve         approver is not the author unless technical admin
    in_review -> draft            send_back       comment required
    approved -> published         publish         company setup must be complete
    published <-> paused          pause / resume
    published | paused -> closed  close           (manual, or auto-close at 23:59 IST by U12's beat)
    closed -> published           reopen          a closing date in the future is required (F07)
    draft | closed -> archived    archive

Every transition locks the row, appends a ``JobReview`` and records ``jobs.job.<action>``. Resuming
a paused post is the action ``published`` (payload ``resumed: true``). The caller has already
decided *who may ask* (``require_permission`` + ``get_job_for``); the kernel re-checks the key on
this job with ``job_permissions(ctx, job)`` as defence in depth.
"""

from __future__ import annotations

from datetime import datetime

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.companies.selectors import require_setup_complete
from apps.jobs.models import JobPost, JobReview
from apps.jobs.scoping import job_permissions
from core import registries
from core.errors import Forbidden, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

# (from, to) -> JobReview action
TRANSITIONS: dict[tuple[str, str], str] = {
    ("draft", "in_review"): "submitted",
    ("in_review", "approved"): "approved",
    ("in_review", "draft"): "sent_back",
    ("approved", "published"): "published",
    ("published", "paused"): "paused",
    ("paused", "published"): "published",
    ("published", "closed"): "closed",
    ("paused", "closed"): "closed",
    ("closed", "published"): "reopened",
    ("draft", "archived"): "archived",
    ("closed", "archived"): "archived",
}

ACTION_PERMISSION = {
    "submitted": "jobs.submit_review",
    "approved": "jobs.approve",
    "sent_back": "jobs.approve",
    "published": "jobs.publish",
    "paused": "jobs.publish",
    "closed": "jobs.publish",
    "reopened": "jobs.publish",
    "archived": "jobs.publish",
}

LIVE_STATES = ("approved", "published", "paused")  # edited -> back to review (require_re_review)


def approval_blocked_reason(job: JobPost, ctx) -> str | None:
    """Separation of duties (C14): why ``ctx``'s user may not approve this post, or None. The author
    may not, and neither may the person whose edit sent an approved post back to review
    (``auto_returned``). The technical admin is exempt (logged as an override by the caller)."""
    if ctx.user is None or ctx.is_technical_admin:
        return None
    if job.created_by_id is not None and job.created_by_id == ctx.user.pk:
        return "You wrote this post, so another person has to approve it."
    last = JobReview.objects.filter(job_post=job).order_by("-created_at", "-id").first()
    if last is not None and last.action == "auto_returned" and last.actor_id == ctx.user.pk:
        return "Your edit sent this post back to review, so another person has to approve it."
    return None


def _last_review_actor(job: JobPost):
    last = JobReview.objects.filter(job_post=job).order_by("-created_at", "-id").first()
    return last.actor_id if last is not None and last.action == "auto_returned" else None


def _require_atomic() -> None:
    if not connection.in_atomic_block:
        raise RuntimeError("This must run inside transaction.atomic() (it relies on row locks).")


def _lock_job(job_id, ctx) -> JobPost:
    try:
        job = JobPost.objects.select_for_update().get(pk=job_id)
    except JobPost.DoesNotExist:
        raise NotFound("We could not find that job.") from None
    if job.company_id != ctx.company.pk:  # another company's job is never revealed
        raise NotFound("We could not find that job.")
    return job


def increment_hired_count(job_post_id) -> int:
    """Add one to ``hired_count`` under a row lock; returns the new count. Called by
    ``move_stage`` when an application reaches Hired. Call inside ``atomic()``."""
    _require_atomic()
    try:
        job = JobPost.objects.select_for_update().get(pk=job_post_id)
    except JobPost.DoesNotExist:
        raise NotFound("We could not find that job.") from None
    JobPost.objects.filter(pk=job.pk).update(hired_count=F("hired_count") + 1)
    return job.hired_count + 1


# --- registries (CONTRACTS 4.23) ---


def job_readiness_missing(job: JobPost) -> list[str]:
    """Codes from every ``job_readiness`` provider (jobs: ``PANEL_MISSING``; assessments:
    ``MAX_MARKS_MISSING``; documents: ``CHECKLIST_MISSING``; offers: ``OFFER_TEMPLATE_MISSING``),
    without duplicates, in provider order. Empty = ready for review."""
    missing: list[str] = []
    for _name, provider in registries.job_readiness.items():
        for code in provider(job) or []:
            if code not in missing:
                missing.append(code)
    return missing


def run_clone_hooks(*, source_job: JobPost, new_job: JobPost, ctx) -> None:
    """Call every ``job_clone_hooks`` provider (forms, assessments, documents, offers) so each
    copies its part of the job (F08). Runs in the caller's transaction."""
    for _name, hook in registries.job_clone_hooks.items():
        hook(source_job=source_job, new_job=new_job, ctx=ctx)


# --- transitions ---


def transition_job(
    *,
    job_id,
    to_state: str,
    ctx,
    comment: str = "",
    request=None,
    closing_at: datetime | None = None,
) -> JobPost:
    """Move a job post along the table above. Errors: ``STATE_NOT_ALLOWED`` 409 (no such
    transition, including repeating one that already happened), ``JOB_NOT_READY`` 409 with
    ``fieldErrors.missing``, ``SELF_APPROVAL_NOT_ALLOWED`` 403, ``FORBIDDEN`` 403,
    ``VALIDATION_ERROR`` 400 (comment for send-back, a future closing date for reopen),
    ``NOT_FOUND`` (other company).

    ``closing_at`` (optional) is stored with the move; reopening needs one in the future, either
    passed here or already set on the post.
    """
    comment = (comment or "").strip()
    with transaction.atomic():
        job = _lock_job(job_id, ctx)
        from_state = job.state
        action = TRANSITIONS.get((from_state, to_state))
        if action is None:
            raise StateNotAllowed(f"A job post that is {from_state} cannot become {to_state}.")
        # Keys are resolved ON THIS JOB (FOLLOWUPS U06 re-check): a panel-only user never holds a
        # role key here, even if a view forgot get_job_for. System contexts hold every key.
        if ACTION_PERMISSION[action] not in job_permissions(ctx, job):
            raise Forbidden("You do not have permission to do that.")

        payload: dict = {"before": {"state": from_state}, "after": {"state": to_state}}
        if action == "sent_back" and not comment:
            raise ValidationFailed(
                "Tell the author what to change.",
                field_errors={"comment": ["Enter a comment."]},
            )
        if action == "submitted":
            missing = job_readiness_missing(job)
            if missing:
                raise StateNotAllowed(
                    "The job post is not ready for review yet.",
                    code="JOB_NOT_READY",
                    field_errors={"missing": missing},
                )
        if action == "approved":
            if ctx.actor is None:
                raise Forbidden("An approval needs a signed-in person.")
            blocked = approval_blocked_reason(job, ctx)
            if blocked:
                raise Forbidden(blocked, code="SELF_APPROVAL_NOT_ALLOWED")
            if ctx.is_technical_admin and (
                (job.created_by_id is not None and job.created_by_id == ctx.actor.pk)
                or _last_review_actor(job) == ctx.actor.pk
            ):
                payload["override"] = "approvals.override_sod"  # C14: allowed and logged
                comment = (
                    comment or "Approved by the technical admin (separation of duties override)."
                )
        if action in ("published", "reopened"):
            require_setup_complete(job.company)
            missing = job_readiness_missing(job)  # a provider may have changed since approval
            if missing:
                raise StateNotAllowed(
                    "The job post is not ready to be published.",
                    code="JOB_NOT_READY",
                    field_errors={"missing": missing},
                )
        if closing_at is not None:
            job.closing_at = closing_at
        if action == "reopened":
            if job.closing_at is None or job.closing_at <= timezone.now():
                raise ValidationFailed(
                    "Set a closing date in the future to reopen this post.",
                    field_errors={"closing_at": ["Enter a closing date in the future."]},
                )
        if action == "published":
            if from_state == "paused":
                payload["resumed"] = True
                comment = comment or "Resumed after pause."
            elif job.published_at is None:
                job.published_at = timezone.now()
        if action == "reopened" and job.published_at is None:
            job.published_at = timezone.now()

        job.state = to_state
        job.updated_by = ctx.actor
        job.save(update_fields=["state", "published_at", "closing_at", "updated_by", "updated_at"])
        JobReview.objects.create(
            job_post=job, action=action, comment=comment, actor=ctx.actor, created_by=ctx.actor
        )
        if comment:
            payload["comment"] = comment
        record_event(
            event_type=f"jobs.job.{action}",
            actor=ctx.actor,
            company=ctx.company,
            subject=job,
            payload=payload,
            request=request,
            source=ctx.source,
        )
        return job


def require_re_review(*, job_id, reason: str, ctx, request=None) -> None:
    """An approved, published or paused post that was edited (title, description, salary, form)
    goes back to ``in_review`` and stops accepting applications until approved and published
    again. No-op for draft, in_review, closed and archived. Writes ``JobReview(auto_returned)``."""
    with transaction.atomic():
        job = _lock_job(job_id, ctx)
        if job.state not in LIVE_STATES:
            return
        from_state = job.state
        job.state = "in_review"
        job.updated_by = ctx.actor
        job.save(update_fields=["state", "updated_by", "updated_at"])
        reason = (reason or "").strip() or "Edited after approval."
        JobReview.objects.create(
            job_post=job,
            action="auto_returned",
            comment=reason,
            actor=ctx.actor,
            created_by=ctx.actor,
        )
        record_event(
            event_type="jobs.job.auto_returned",
            actor=ctx.actor,
            company=ctx.company,
            subject=job,
            payload={
                "before": {"state": from_state},
                "after": {"state": "in_review"},
                "comment": reason,
            },
            request=request,
            source=ctx.source,
        )
