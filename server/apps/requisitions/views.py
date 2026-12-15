"""Requisitions API: one APIView per action (CONTRACTS section 3). Keys in brackets.

GET   requisitions                list: search, filters, sort, cursor        [requisitions.view]
POST  requisitions                raise a draft                              [requisitions.create]
GET   requisitions/<id>           one requisition                            [requisitions.view]
PATCH requisitions/<id>           edit a draft or returned one               [requisitions.create]
POST  requisitions/<id>/submit    draft or returned -> submitted             [requisitions.create]
POST  requisitions/<id>/approve   {note?} submitted -> approved (locked)     [requisitions.approve]
POST  requisitions/<id>/return    {comment} submitted -> returned            [requisitions.approve]
POST  requisitions/<id>/close     {comment?} approved -> closed              [requisitions.approve]
GET   requisitions/<id>/history   events with before/after                   [requisitions.view]
GET   requisitions/export         xlsx or csv of the filtered list           [requisitions.view]
POST  requisitions/bulk/approve   {ids|filter} -> BulkResult                 [requisitions.approve]
POST  requisitions/bulk/return    {ids|filter, comment} -> BulkResult        [requisitions.approve]
Edits take ``expectedUpdatedAt`` (409 STALE_WRITE); every write needs an Idempotency-Key.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.requisitions import selectors, services
from apps.requisitions.models import Requisition
from apps.requisitions.services._common import clean_comment
from core.bulk import resolve_selection, run_bulk
from core.events import history_for
from core.exporter import ExportColumn, ListExportView
from core.filters import apply_filters
from core.pagination import paginate
from core.permissions.drf import require_permission
from core.views import CompanyAPIView

CanView = require_permission("requisitions.view")
CanCreate = require_permission("requisitions.create")
CanApprove = require_permission("requisitions.approve")


class _Text(serializers.CharField):
    """Accepts blanks and long text so the service gives the friendly field error."""

    def __init__(self, **kwargs):
        super().__init__(
            allow_blank=True, trim_whitespace=False, max_length=20000, required=False, **kwargs
        )


class _Loose(serializers.JSONField):
    """Numbers, dates and ids arrive as anything; the service checks them and says what is wrong."""

    def __init__(self, **kwargs):
        super().__init__(required=False, allow_null=True, **kwargs)


class RequisitionInputSerializer(serializers.Serializer):
    department = _Loose()
    role_title = _Text()
    grade = _Text()
    openings = _Loose()
    reason = _Text()
    replacing_whom = _Text()
    former_employee_name = _Text()
    former_employee_id = _Text()
    justification = _Text()
    budget_min = _Loose()
    budget_max = _Loose()
    target_joining = _Loose()


class UpdateInputSerializer(RequisitionInputSerializer):
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class NoteInputSerializer(serializers.Serializer):
    note = _Text()
    comment = _Text()


class BulkInputSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    filter = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)
    comment = _Text()


def _fields(data: dict) -> dict:
    return {k: v for k, v in data.items() if k != "expected_updated_at"}


class RequisitionListCreateView(CompanyAPIView):
    def get_permissions(self):
        return [(CanCreate if self.request.method == "POST" else CanView)()]

    def get(self, request, company):
        ctx = request.ctx
        qs = apply_filters(selectors.listing(ctx), request.query_params, selectors.FILTER_SPEC)
        return Response(
            paginate(qs, request.query_params, to_payload=lambda r: selectors.to_payload(ctx, r))
        )

    def post(self, request, company):
        body = RequisitionInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        created = services.create_requisition(request.ctx, body.validated_data, request=request)
        return Response(selectors.payload_for_id(request.ctx, created.pk), status=201)


class RequisitionDetailView(CompanyAPIView):
    def get_permissions(self):
        return [(CanCreate if self.request.method == "PATCH" else CanView)()]

    def get(self, request, company, id):
        ctx = request.ctx
        return Response(selectors.to_payload(ctx, selectors.get_detail(ctx, id)))

    def patch(self, request, company, id):
        body = UpdateInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        services.update_requisition(
            request.ctx,
            id,
            _fields(data),
            expected_updated_at=data.get("expected_updated_at"),
            request=request,
        )
        return Response(selectors.payload_for_id(request.ctx, id))


class RequisitionSubmitView(CompanyAPIView):
    permission_classes = [CanCreate]

    def post(self, request, company, id):
        services.submit_requisition(request.ctx, id, request=request)
        return Response(selectors.payload_for_id(request.ctx, id))


class RequisitionApproveView(CompanyAPIView):
    permission_classes = [CanApprove]

    def post(self, request, company, id):
        body = NoteInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        note = body.validated_data.get("note") or body.validated_data.get("comment") or ""
        services.approve_requisition(request.ctx, id, note=note, request=request)
        return Response(selectors.payload_for_id(request.ctx, id))


class RequisitionReturnView(CompanyAPIView):
    permission_classes = [CanApprove]

    def post(self, request, company, id):
        body = NoteInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        comment = body.validated_data.get("comment") or body.validated_data.get("note") or ""
        services.return_requisition(request.ctx, id, comment=comment, request=request)
        return Response(selectors.payload_for_id(request.ctx, id))


class RequisitionCloseView(CompanyAPIView):
    permission_classes = [CanApprove]

    def post(self, request, company, id):
        body = NoteInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        comment = body.validated_data.get("comment") or body.validated_data.get("note") or ""
        services.close_requisition(request.ctx, id, comment=comment, request=request)
        return Response(selectors.payload_for_id(request.ctx, id))


class RequisitionHistoryView(CompanyAPIView):
    permission_classes = [CanView]

    def get(self, request, company, id):
        found = selectors.get_detail(request.ctx, id)
        items = history_for(
            subject_type="requisitions.requisition",
            subject_id=found.pk,
            company_id=request.ctx.company.pk,
        )
        return Response({"results": items})


# --- bulk ---


def can_decide_row(item, ctx) -> bool:
    """Module-level so a worker can re-apply it (CONTRACTS 13.1)."""
    return ctx.has("requisitions.approve")


def approve_row(item, ctx, *, request=None) -> None:
    """Module-level row function: runs in the request, or in a worker above 500 rows."""
    services.approve_requisition(ctx, item, request=request)


def return_row(item, ctx, *, request=None, comment: str = "") -> None:
    services.return_requisition(ctx, item, comment=comment, request=request)


def _selection(request) -> tuple[list, dict]:
    body = BulkInputSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    data = body.validated_data
    selection = resolve_selection(
        {k: data[k] for k in ("ids", "filter") if k in data},
        queryset=selectors.listing(request.ctx),
        spec=selectors.FILTER_SPEC,
    )
    return selection, data


class RequisitionBulkApproveView(CompanyAPIView):
    permission_classes = [CanApprove]

    def post(self, request, company):
        selection, _ = _selection(request)
        result = run_bulk(
            selection,
            approve_row,
            request.ctx,
            "requisitions.requisition.bulk_approved",
            row_permission=can_decide_row,
            request=request,
            params={},
        )
        return Response(result, status=202 if result.get("jobRunId") else 200)


class RequisitionBulkReturnView(CompanyAPIView):
    permission_classes = [CanApprove]

    def post(self, request, company):
        selection, data = _selection(request)
        comment = clean_comment(data.get("comment"), required=True)
        result = run_bulk(
            selection,
            return_row,
            request.ctx,
            "requisitions.requisition.bulk_returned",
            row_permission=can_decide_row,
            request=request,
            extra={"comment": comment},
            params={"comment": comment},
        )
        return Response(result, status=202 if result.get("jobRunId") else 200)


# --- export ---


class RequisitionsExport(ListExportView):
    permission = "requisitions.view"
    screen = "Requisitions"
    filter_spec = selectors.FILTER_SPEC
    columns = [
        ExportColumn("number", "Number"),
        ExportColumn("roleTitle", "Role"),
        ExportColumn("department", "Department"),
        ExportColumn("grade", "Grade"),
        ExportColumn("openings", "Openings", "number"),
        ExportColumn("reason", "Reason"),
        ExportColumn("replacingWhom", "Replacing"),
        ExportColumn("formerEmployeeName", "Former employee"),
        ExportColumn("formerEmployeeId", "Former employee ID"),
        ExportColumn("budgetMin", "Budget from (₹ p.a.)", "money"),
        ExportColumn("budgetMax", "Budget to (₹ p.a.)", "money"),
        ExportColumn("targetJoining", "Target joining", "date"),
        ExportColumn("state", "Status"),
        ExportColumn("raisedBy", "Raised by"),
        ExportColumn("decidedBy", "Decided by"),
        ExportColumn("decidedAt", "Decided at", "datetime"),
        ExportColumn("createdAt", "Created at", "datetime"),
    ]

    def get_queryset(self, ctx):
        return selectors.listing(ctx)

    def row(self, obj: Requisition, ctx) -> dict:
        return {
            "number": obj.number or "",
            "roleTitle": obj.role_title,
            "department": obj.department.name,
            "grade": obj.grade,
            "openings": obj.openings,
            "reason": obj.get_reason_display(),
            "replacingWhom": obj.replacing_whom,
            "formerEmployeeName": obj.former_employee_name,
            "formerEmployeeId": obj.former_employee_id,
            "budgetMin": obj.budget_min,
            "budgetMax": obj.budget_max,
            "targetJoining": obj.target_joining,
            "state": obj.get_state_display(),
            "raisedBy": obj.raised_by.full_name,
            "decidedBy": obj.decided_by.full_name if obj.decided_by_id else "",
            "decidedAt": obj.decided_at,
            "createdAt": obj.created_at,
        }
