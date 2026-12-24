"""Interview API for staff: one APIView per action (CONTRACTS section 3).

GET    interviews                              list (filters, sort, cursor)      view
POST   applications/<id>/interviews            schedule one                      manage
POST   interviews/bulk-schedule                schedule a day of slots           manage
POST   interviews/bulk-schedule/preview        the computed slots, no writes     manage
PATCH  interviews/<id>                         reschedule                        manage
POST   interviews/<id>/postpone | cancel       {reason, senderId}                manage
POST   interviews/<id>/response                set the answer by hand            manage

Interview day (U25):
GET    interview-batches/<id>                  the day list with attendance      view
POST   interviews/<id>/attendance              present | absent                  attendance
GET    interviews/<id>/packet                  the interview packet              packet.view
GET    applications/<id>/packet                the same, by application          packet.view
POST   interviews/<id>/decision                the panel's decision and score    decide (panel)
POST   interviews/<id>/negotiated-salary       forward the salary                forward (panel)
GET    applications/<id>/negotiated-salary     read it (every read is logged)    salary.view
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from apps.applications.scoping import get_application_for
from apps.interviews import selectors
from apps.interviews.serializers import (
    AttendanceInputSerializer,
    BulkPreviewInputSerializer,
    BulkScheduleInputSerializer,
    DecisionInputSerializer,
    ReasonInputSerializer,
    RescheduleInputSerializer,
    ResponseInputSerializer,
    SalaryInputSerializer,
    ScheduleInputSerializer,
)
from apps.interviews.services import attendance, change, decision, salary, schedule
from apps.jobs.scoping import panel_jobs
from core.errors import Forbidden, ValidationFailed
from core.filters import apply_filters
from core.pagination import paginate
from core.permissions.drf import require_permission
from core.ratelimit import throttle
from core.views import CompanyAPIView


class CanView(BasePermission):
    """Staff hold ``interviews.view`` by role; a panel member holds it per job (E08). A user with
    neither a role key nor a panel seat is refused; rows are then scoped by the selectors."""

    message = "You do not have permission to do this."

    def has_permission(self, request, view) -> bool:
        ctx = request.ctx
        if ctx.has(selectors.VIEW_KEY) or panel_jobs(ctx).exists():
            return True
        raise Forbidden(self.message)


CanManage = require_permission(selectors.MANAGE_KEY)
CanAttend = require_permission(selectors.ATTENDANCE_KEY)
CanViewSalary = require_permission(selectors.SALARY_VIEW_KEY)


def holds_or_panel(key: str) -> type[BasePermission]:
    """A key held by role and/or per job as a panel member (CONTRACTS 5.3): refuse early a user who
    has neither; the selectors then decide per application (403 or 404)."""

    class HoldsOrPanel(BasePermission):
        message = "You do not have permission to do this."

        def has_permission(self, request, view) -> bool:
            ctx = request.ctx
            if ctx.has(key) or panel_jobs(ctx).exists():
                return True
            raise Forbidden(self.message)

    HoldsOrPanel.__name__ = f"HoldsOrPanel[{key}]"
    return HoldsOrPanel


CanPacket = holds_or_panel(selectors.PACKET_KEY)
CanDecide = holds_or_panel(selectors.DECIDE_KEY)
CanForward = holds_or_panel(selectors.FORWARD_KEY)


def _row(ctx, interview_id) -> dict:
    found = selectors.with_related(selectors.visible_interviews(ctx)).get(pk=interview_id)
    return selectors.row_payload(found)


def _mail(values: dict) -> dict:
    return {
        "sender_id": values.get("sender_id"),
        "cc": list(values.get("cc") or []),
        "bcc": list(values.get("bcc") or []),
    }


class InterviewListView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanView]

    def get(self, request, company):
        base = selectors.visible_interviews(request.ctx)
        mine = request.query_params.get("mine")
        if mine:
            # "My panels": only the jobs the caller holds a panel seat on (AS-288).
            if mine != "panel":
                raise ValidationFailed(
                    "Use mine=panel.", field_errors={"mine": ["Use mine=panel."]}
                )
            base = base.filter(application__job_post__in=panel_jobs(request.ctx).values("pk"))
        qs = selectors.with_related(
            apply_filters(base, request.query_params, selectors.filter_spec())
        )
        page = paginate(qs, request.query_params, to_payload=selectors.row_payload)
        selectors.enrich_list_rows(request.ctx, page["results"])
        return Response(page)


class ScheduleView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def post(self, request, company, id):
        data = ScheduleInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        interview = schedule.schedule_interview(
            request.ctx,
            id,
            round_no=v["round_no"],
            starts_at=v["starts_at"],
            duration_minutes=v["duration_minutes"],
            mode=v["mode"],
            venue=v.get("venue", ""),
            meeting_url=v.get("meeting_url", ""),
            candidate_note=v.get("candidate_note", ""),
            request=request,
            **_mail(v),
        )
        return Response(_row(request.ctx, interview.pk), status=201)


class BulkScheduleView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def post(self, request, company):
        data = BulkScheduleInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(schedule.bulk_schedule(request.ctx, data.validated_data, request=request))


class BulkSchedulePreviewView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def post(self, request, company):
        data = BulkPreviewInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(schedule.preview_bulk(request.ctx, data.validated_data))


class InterviewDetailView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def patch(self, request, company, id):
        data = RescheduleInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        interview = change.reschedule_interview(
            request.ctx,
            id,
            starts_at=v.get("starts_at"),
            duration_minutes=v.get("duration_minutes"),
            mode=v.get("mode"),
            venue=v.get("venue"),
            meeting_url=v.get("meeting_url"),
            candidate_note=v.get("candidate_note"),
            expected_updated_at=v.get("expected_updated_at"),
            request=request,
            **_mail(v),
        )
        return Response(_row(request.ctx, interview.pk))


class PostponeView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def post(self, request, company, id):
        data = ReasonInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        interview = change.postpone_interview(
            request.ctx, id, reason=v["reason"], request=request, **_mail(v)
        )
        return Response(_row(request.ctx, interview.pk))


class CancelView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def post(self, request, company, id):
        data = ReasonInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        interview = change.cancel_interview(
            request.ctx, id, reason=v["reason"], request=request, **_mail(v)
        )
        return Response(_row(request.ctx, interview.pk))


class ResponseView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def post(self, request, company, id):
        data = ResponseInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        interview = change.set_response(
            request.ctx, id, response=v["response"], reason=v.get("reason", ""), request=request
        )
        return Response(_row(request.ctx, interview.pk))


# --- interview day (U25) ----------------------------------------------------------------------


class BatchDetailView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanView]

    def get(self, request, company, id):
        return Response(selectors.batch_payload(request.ctx, id))


class AttendanceView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanAttend]

    def post(self, request, company, id):
        data = AttendanceInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        interview = attendance.set_attendance(
            request.ctx, id, attendance=data.validated_data["attendance"], request=request
        )
        return Response(_row(request.ctx, interview.pk))


def _packet_response(request, application, interview=None) -> Response:
    from apps.applications.selectors import Viewer
    from apps.applications.services import access

    ctx = request.ctx
    payload = selectors.packet_payload(ctx, application, interview=interview)
    access.record_contact_viewed(ctx, application, Viewer(ctx), request=request)
    response = Response(payload)
    response["Cache-Control"] = "private, no-store"
    return response


class ApplicationPacketView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanPacket]

    def get(self, request, company, id):
        application = get_application_for(request.ctx, id, need=selectors.PACKET_KEY)
        return _packet_response(request, application)


class InterviewPacketView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanPacket]

    def get(self, request, company, id):
        interview = selectors.get_interview_for(request.ctx, id, need=selectors.PACKET_KEY)
        return _packet_response(request, interview.application, interview)


class DecisionView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanDecide]

    def post(self, request, company, id):
        data = DecisionInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        row = decision.record_decision(
            request.ctx,
            id,
            decision=v.get("decision"),
            score=v.get("score"),
            panel_present_ids=v.get("panel_present_ids"),
            note=v.get("note") or "",
            change_reason=v.get("change_reason") or "",
            request=request,
        )
        job = row.interview.application.job_post
        return Response(selectors.decision_payload(row, job, latest_ids={row.pk}), status=201)


class NegotiatedSalaryForwardView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanForward]
    # A forwarder never sees the figure; a cap keeps the endpoint from being used to probe it.
    throttle_classes = [throttle("salary-forward", "10/m")]

    def post(self, request, company, id):
        data = SalaryInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        row = salary.forward_salary(
            request.ctx,
            id,
            amount=v.get("amount"),
            basis=v.get("basis"),
            note=v.get("note") or "",
            correction_reason=v.get("correction_reason") or "",
            request=request,
        )
        # Only when and by whom: the forwarder never gets the figure back, and a stored
        # idempotent response holds no secret.
        return Response(
            {
                "forwarded_at": selectors.iso(row.created_at),
                "forwarded_by": row.forwarded_by.full_name,
            },
            status=201,
        )


class NegotiatedSalaryView(CompanyAPIView):
    """Reads the amount, so the answer is never cached and every call is logged."""

    permission_classes = [*CompanyAPIView.permission_classes, CanViewSalary]

    def get(self, request, company, id):
        response = Response(salary.salary_entries(request.ctx, id, request=request))
        response["Cache-Control"] = "private, no-store"
        return response
