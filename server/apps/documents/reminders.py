"""The documents reminder (H08, U22 C4): two IST days before the due date, at 10:00 IST (the beat
entry in ``schedules``), one ``documents_reminder`` email for each request that is still with the
candidate (``sent`` or ``sent_back``).

Running it again the same day sends nothing new: the email carries
``dedupe_key = docs-reminder:<request id>:<due date>``.
"""

from __future__ import annotations

import datetime as dt

import structlog

from apps.companies.models import SenderAddress
from apps.documents import common
from apps.documents.models import DocumentRequest
from core.formatting import IST, fmt_date_long
from core.messaging import send_email

log = structlog.get_logger("hrms.documents.reminders")


def reminder_key(doc_request: DocumentRequest) -> str:
    return f"docs-reminder:{doc_request.pk}:{common.due_date_of(doc_request.due_at).isoformat()}"


def _window(today: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """The IST day that is two days from ``today``, as a half-open range of instants."""
    day = today + dt.timedelta(days=common.REMINDER_DAYS_BEFORE)
    start = dt.datetime.combine(day, dt.time(0, 0), tzinfo=IST)
    return start, start + dt.timedelta(days=1)


def due_requests(today: dt.date):
    start, end = _window(today)
    return (
        DocumentRequest.objects.filter(
            state__in=common.OPEN_FOR_CANDIDATE, due_at__gte=start, due_at__lt=end
        )
        .filter(application__is_open=True, application__company__status="active")
        .select_related("application__candidate", "application__job_post", "application__company")
        .order_by("created_at", "id")
    )


def send_due_reminders() -> dict:
    """Send every reminder that is due today (IST). One request failing never stops the rest."""
    counts = {"sent": 0, "failed": 0}
    for doc_request in due_requests(common.today_ist()):
        application = doc_request.application
        candidate = application.candidate
        sender_id = doc_request.sender_id
        if (
            sender_id
            and not SenderAddress.objects.filter(
                pk=sender_id, company_id=application.company_id, status="active"
            ).exists()
        ):
            sender_id = None  # the sender was switched off since: the company default is used
        try:
            send_email(
                company_id=application.company_id,
                email_type="documents_reminder",
                to=[candidate.email],
                sender_id=sender_id,
                context={
                    "candidate_name": candidate.full_name,
                    "job_title": application.job_post.title,
                    "application_number": application.number,
                    "status_link": common.status_link(application),
                    "due_date_long": fmt_date_long(doc_request.due_at),
                },
                application_id=application.pk,
                candidate_id=candidate.pk,
                dedupe_key=reminder_key(doc_request),
            )
            counts["sent"] += 1
        except Exception:  # noqa: BLE001 - one bad row must not stop the others
            counts["failed"] += 1
            log.exception("documents.reminder.failed", request_id=str(doc_request.pk))
    return counts
