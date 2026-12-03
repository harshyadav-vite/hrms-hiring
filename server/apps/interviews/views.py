"""Interview API for staff: one APIView per action (CONTRACTS section 3).

GET    interviews                              list (filters, sort, cursor)      view
POST   applications/<id>/interviews            schedule one                      manage
POST   interviews/bulk-schedule                schedule a day of slots           manage
POST   interviews/bulk-schedule/preview        the computed slots, no writes     manage
PATCH  interviews/<id>                         reschedule                        manage
POST   interviews/<id>/postpone | cancel       {reason, senderId}                manage
POST   interviews/<id>/response                set the answer by hand            manage
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from apps.interviews import selectors
from apps.interviews.serializers import (
    BulkPreviewInputSerializer,
    BulkScheduleInputSerializer,
    ReasonInputSerializer,
    RescheduleInputSerializer,
    ResponseInputSerializer,
    ScheduleInputSerializer,
)
from apps.interviews.services import change, schedule
from apps.jobs.scoping import panel_jobs
from core.errors import Forbidden
from core.filters import apply_filters
from core.pagination import paginate
from core.permissions.drf import require_permission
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
        qs = selectors.with_related(
            apply_filters(
                selectors.visible_interviews(request.ctx),
                request.query_params,
                selectors.filter_spec(),
            )
        )
        return Response(paginate(qs, request.query_params, to_payload=selectors.row_payload))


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
