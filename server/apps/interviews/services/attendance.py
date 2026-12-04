"""Attendance on interview day (U25 C1, plan "Interview day: the physical test" step 1, H07, H09).

The recruiter, hiring manager or HR admin marks a scheduled candidate Present or Absent. Absent is
a no-show and nothing else happens: the application stays in Interview and the recruiter decides
(H07). Marking the same value again is 409 ``CONFLICT``; changing it writes a new event with the
before and after. Only a scheduled interview of an open application takes attendance.
"""

from __future__ import annotations

from django.db import transaction

from apps.applications.kernel import lock_application
from apps.interviews import selectors
from apps.interviews.models import Interview
from core.base_models import diff_changed
from core.errors import Conflict, StateNotAllowed
from core.events import record_event

ATTENDANCE = ("present", "absent")


def set_attendance(ctx, interview_id, *, attendance: str, request=None) -> Interview:
    with transaction.atomic():
        found = selectors.get_interview_for(ctx, interview_id, need=selectors.ATTENDANCE_KEY)
        application = lock_application(found.application_id)
        interview = Interview.objects.select_for_update().get(pk=found.pk)
        if interview.state != "scheduled":
            raise StateNotAllowed(
                "Attendance can only be marked on a scheduled interview. "
                f"This one is {interview.state}."
            )
        if not application.is_open:
            raise StateNotAllowed("This application is closed, so attendance cannot be changed.")
        if interview.attendance == attendance:
            raise Conflict(
                f"Already marked {attendance}.",
                code="CONFLICT",
            )
        before = {"attendance": interview.attendance}
        interview.attendance = attendance
        interview.updated_by = ctx.actor
        interview.save(update_fields=["attendance", "updated_at", "updated_by"])
        record_event(
            event_type="interviews.interview.attendance_set",
            actor=ctx.actor,
            company=ctx.company,
            subject=interview,
            request=request,
            source=ctx.source,
            payload={
                **diff_changed(before, {"attendance": attendance}),
                "application_id": str(interview.application_id),
                "round_no": interview.round_no,
            },
        )
    return interview
