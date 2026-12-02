"""Review and state actions on a job post (submit, approve, send back, publish, pause, resume,
close, reopen, archive). Every move goes through ``apps.jobs.kernel.transition_job``; this module
adds the rules around it: who may ask (keys resolved on this job), the state each action starts
from, the tab-1 completeness check before review, and the notifications."""

from __future__ import annotations

import datetime as dt

from django.db import transaction

from apps.jobs.kernel import job_readiness_missing, transition_job
from apps.jobs.models import JobPost, JobReview
from apps.jobs.scoping import get_job_for
from apps.jobs.selectors import ACTION_KEY, closing_at_for, details_missing
from apps.notifications.selectors import users_with_permission
from apps.notifications.services.notify import notify
from core.errors import StateNotAllowed, ValidationFailed
from core.filters import IST

# action -> (states it may start from, state it ends in)
ACTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "submit_review": (("draft",), "in_review"),
    "approve": (("in_review",), "approved"),
    "send_back": (("in_review",), "draft"),
    "publish": (("approved",), "published"),
    "pause": (("published",), "paused"),
    "resume": (("paused",), "published"),
    "close": (("published", "paused"), "closed"),
    "reopen": (("closed",), "published"),
    "archive": (("draft", "closed"), "archived"),
}

AUTO_CLOSE_COMMENT = "Closed automatically: the closing date has passed (23:59 IST)."


def _builder_link(job: JobPost) -> str:
    return f"/c/{job.company.slug}/jobs/{job.pk}/build"


def _notify_after(ctx, job: JobPost, action: str, comment: str) -> None:
    review = JobReview.objects.filter(job_post=job).order_by("-created_at", "-id").first()
    key = f"{review.pk}" if review else ""
    actor_id = ctx.user.pk if ctx.user else None
    if action == "submit_review":
        approvers = [
            u
            for u in users_with_permission(ctx.company.pk, "jobs.approve")
            if u != actor_id and u != job.created_by_id
        ]
        notify(
            company_id=ctx.company.pk,
            user_ids=approvers,
            type="job.awaiting_review",
            title=f"Job post waiting for review: {job.title}",
            body=f"{ctx.user.full_name if ctx.user else 'Someone'} submitted it for review.",
            link=_builder_link(job),
            actor=ctx.actor,
            dedupe_key=f"job.awaiting_review:{key}",
        )
    elif action in ("approve", "send_back") and job.created_by_id and job.created_by_id != actor_id:
        approved = action == "approve"
        notify(
            company_id=ctx.company.pk,
            user_ids=[job.created_by_id],
            type="job.review_decided",
            title=f"{'Approved' if approved else 'Sent back'}: {job.title}",
            body=comment if comment else ("It is ready to publish." if approved else ""),
            link=_builder_link(job),
            actor=ctx.actor,
            dedupe_key=f"job.review_decided:{key}",
        )


def run_action(
    ctx,
    job_id,
    action: str,
    *,
    comment: str = "",
    closing_date: dt.date | None = None,
    request=None,
) -> JobPost:
    """Do ``action`` on the job and return it.

    Errors: ``NOT_FOUND`` (outside scope / other company), ``FORBIDDEN`` (no key on this job),
    ``STATE_NOT_ALLOWED`` 409 (wrong state, including doing it twice), ``JOB_NOT_READY`` 409 with
    ``fieldErrors.missing`` / ``.details``, ``SELF_APPROVAL_NOT_ALLOWED`` 403,
    ``COMPANY_SETUP_INCOMPLETE`` 409 (publish/reopen), ``VALIDATION_ERROR`` 400 (send-back comment,
    reopen date).
    """
    starts, ends = ACTIONS[action]
    comment = (comment or "").strip()
    with transaction.atomic():
        job = get_job_for(ctx, job_id, need=ACTION_KEY[action])
        job = JobPost.objects.select_for_update().select_related("company").get(pk=job.pk)
        if job.state not in starts:
            raise StateNotAllowed(
                f"A job post that is {job.state.replace('_', ' ')} cannot be that."
            )
        closing_at = None
        if action == "reopen":
            if closing_date is None:
                raise ValidationFailed(
                    "Set a closing date to reopen this post.",
                    field_errors={"closing_date": ["Enter a closing date."]},
                )
            closing_at = closing_at_for(closing_date)
            if closing_at <= dt.datetime.now(IST):
                raise ValidationFailed(
                    "The closing date must be in the future.",
                    field_errors={"closing_date": ["Enter a closing date in the future."]},
                )
        if action == "submit_review":
            details, missing = details_missing(job), job_readiness_missing(job)
            if details or missing:
                raise StateNotAllowed(
                    "The job post is not ready for review yet.",
                    code="JOB_NOT_READY",
                    field_errors={"missing": missing, "details": details},
                )
        job = transition_job(
            job_id=job.pk,
            to_state=ends,
            ctx=ctx,
            comment=comment,
            request=request,
            closing_at=closing_at,
        )
        _notify_after(ctx, job, action, comment)
    return job


def bulk_row(job_id, ctx, *, action: str, request=None) -> None:
    """One row of a bulk close / pause (called inside ``run_bulk``'s savepoint)."""
    run_action(ctx, job_id, action, request=request)
