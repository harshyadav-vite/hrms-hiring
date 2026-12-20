"""The candidate's Confirm / Cannot attend (U21 C3, AS-32).

Awaiting becomes Confirmed or Declined once; the answer is then final for the candidate (staff can
change it by hand, a reschedule puts it back to Awaiting). Allowed only while the application is
open and the interview is Scheduled and in the future. The same answer sent again is a no-op (so a
retried tap is safe); the opposite answer is 409 ``STATE_NOT_ALLOWED``.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.applications.kernel import lock_application
from apps.applications.models import Application
from apps.interviews.models import Interview
from apps.masters import selectors as masters
from apps.notifications.selectors import users_with_permission
from apps.notifications.services.notify import notify
from core.errors import NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

MAX_REASON = 500


def decline_recipients(application: Application) -> list:
    """The job's recruiters; when it has none, everyone who may manage interviews."""
    recruiters = list(
        application.job_post.recruiters.filter(status="active").values_list("pk", flat=True)
    )
    return recruiters or users_with_permission(application.company_id, "interviews.manage")


def candidate_respond(
    application: Application,
    interview_id,
    *,
    response: str,
    reason: str = "",
    ip: str | None = None,
    request=None,
) -> Interview:
    reason = " ".join((reason or "").split())
    if len(reason) > MAX_REASON:
        message = f"Please use {MAX_REASON} characters or fewer."
        raise ValidationFailed(message, field_errors={"reason": [message]})
    if response == "declined" and not reason:
        raise ValidationFailed(
            "Please tell us why you cannot attend.",
            field_errors={"reason": ["A reason is required."]},
        )
    if response == "confirmed":
        reason = ""
    with transaction.atomic():
        locked = lock_application(application.pk)
        interview = (
            Interview.objects.select_for_update()
            .filter(pk=interview_id, application_id=locked.pk)
            .first()
        )
        if interview is None:
            raise NotFound("We could not find that interview.")
        if not locked.is_open:
            raise StateNotAllowed(
                "This application is closed, so the interview cannot be answered."
            )
        if interview.state != "scheduled" or interview.starts_at <= timezone.now():
            raise StateNotAllowed("This interview can no longer be answered.")
        if interview.candidate_response == response:
            return interview  # same answer again: nothing to do
        if interview.candidate_response != "awaiting":
            raise StateNotAllowed(
                "You have already answered. Please contact us if you need to change it."
            )
        now = timezone.now()
        interview.candidate_response = response
        interview.response_reason = reason
        interview.responded_at = now
        interview.response_source = "candidate"
        interview.responded_ip = ip or None
        interview.save()
        application = Application.objects.select_related("job_post", "candidate", "company").get(
            pk=locked.pk
        )
        record_event(
            event_type="interviews.interview.candidate_responded",
            company=application.company,
            subject=interview,
            request=request,
            source="public",
            payload={
                "application_id": str(application.pk),
                "response": response,
                "reason": reason,
                **(
                    {
                        "reason_source": masters.reason_source(
                            application.company, "interview_cant_attend", reason
                        )
                    }
                    if reason
                    else {}
                ),
                "responded_at": now.isoformat(),
            },
        )
        if response == "declined":
            slug = application.company.slug
            notify(
                company_id=application.company_id,
                user_ids=decline_recipients(application),
                type="interview.declined",
                title=f"{application.candidate.full_name} cannot attend the interview",
                body=f"{application.number} - {application.job_post.title}. Reason: {reason}",
                link=f"/c/{slug}/interviews?interviews.response=declined",
                dedupe_key=f"interview.declined:{interview.pk}:{interview.sequence}",
            )
    return interview
