"""Masters API: one APIView per action (CONTRACTS section 3).

GET   masters/<kind>                   list (search, status filter, sort, cursor)   masters.view
POST  masters/<kind>                   create                                       masters.manage
GET   masters/<kind>/<id>              one row                                      masters.view
PATCH masters/<kind>/<id>              edit (expectedUpdatedAt -> 409 STALE_WRITE)  masters.manage
POST  masters/<kind>/<id>/deactivate   {reason}                                     masters.manage
POST  masters/<kind>/<id>/activate                                                  masters.manage
POST  masters/<kind>/bulk/deactivate   {ids|filter, reason} -> BulkResult           masters.manage
POST  masters/<kind>/bulk/activate     {ids|filter} -> BulkResult                   masters.manage
GET   masters/<kind>/export            xlsx or csv of the filtered list             masters.view
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.masters import selectors, services
from apps.masters.kinds import KINDS, Kind, get_kind
from core.bulk import ASYNC_THRESHOLD, Rejected, resolve_selection, run_bulk
from core.errors import ValidationFailed
from core.exporter import ExportColumn, ListExportView
from core.pagination import paginate
from core.permissions.drf import require_permission
from core.views import CompanyAPIView

CanView = require_permission("masters.view")
CanManage = require_permission("masters.manage")


class _Text(serializers.CharField):
    """Accepts blanks and long text so the service gives the friendly field error."""

    def __init__(self, **kwargs):
        super().__init__(allow_blank=True, trim_whitespace=False, max_length=2000, **kwargs)


class MasterInputSerializer(serializers.Serializer):
    name = _Text(required=False)
    label = _Text(required=False)
    code = _Text(required=False)


class UpdateInputSerializer(MasterInputSerializer):
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class ReasonInputSerializer(serializers.Serializer):
    reason = _Text()


class BulkInputSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    filter = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)
    reason = _Text(required=False)


class KindView(CompanyAPIView):
    kind_slug: str = ""

    @property
    def kind(self) -> Kind:
        return get_kind(self.kind_slug)

    def get_permissions(self):
        manage = self.request.method not in ("GET", "HEAD", "OPTIONS")
        return [(CanManage if manage else CanView)()]


class MasterListCreateView(KindView):
    def get(self, request, company):
        kind = self.kind
        qs = selectors.scoped(kind, request.ctx.company)
        from core.filters import apply_filters

        qs = apply_filters(qs, request.query_params, selectors.filter_spec_for(kind))
        return Response(
            paginate(qs, request.query_params, to_payload=lambda o: selectors.to_payload(kind, o))
        )

    def post(self, request, company):
        kind = self.kind
        data = MasterInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        obj = services.create(request.ctx, kind, data.validated_data, request=request)
        return Response(selectors.to_payload(kind, obj), status=201)


class MasterDetailView(KindView):
    def get(self, request, company, id):
        kind = self.kind
        return Response(
            selectors.to_payload(kind, selectors.get_row(kind, request.ctx.company, id))
        )

    def patch(self, request, company, id):
        kind = self.kind
        data = UpdateInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        expected = values.pop("expected_updated_at", None)
        obj = services.update(
            request.ctx, kind, id, values, expected_updated_at=expected, request=request
        )
        return Response(selectors.to_payload(kind, obj))


class MasterDeactivateView(KindView):
    def post(self, request, company, id):
        kind = self.kind
        data = ReasonInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        obj = services.deactivate(
            request.ctx, kind, id, data.validated_data["reason"], request=request
        )
        return Response(selectors.to_payload(kind, obj))


class MasterActivateView(KindView):
    def post(self, request, company, id):
        kind = self.kind
        obj = services.activate(request.ctx, kind, id, request=request)
        return Response(selectors.to_payload(kind, obj))


def _selection(request, kind: Kind) -> tuple[list, dict]:
    body = BulkInputSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    data = body.validated_data
    selection = resolve_selection(
        {k: data[k] for k in ("ids", "filter") if k in data},
        queryset=selectors.scoped(kind, request.ctx.company),
        spec=selectors.filter_spec_for(kind),
    )
    # The reason and the request travel with the row function, which a worker could not carry,
    # so these small lists are always handled in the request.
    if len([s for s in selection if not isinstance(s, Rejected)]) > ASYNC_THRESHOLD:
        raise ValidationFailed(
            f"Select at most {ASYNC_THRESHOLD} rows at a time.", code="TOO_MANY_ROWS"
        )
    return selection, data


def _bulk_status(result: dict) -> int:
    return 200


class MasterBulkDeactivateView(KindView):
    def post(self, request, company):
        kind = self.kind
        selection, data = _selection(request, kind)
        reason = services.clean_reason(data.get("reason"))

        def row(row_id, ctx):
            services.deactivate(ctx, kind, row_id, reason, request=request)

        result = run_bulk(
            selection, row, request.ctx, kind.event("bulk_deactivated"),
            request=request, extra={"reason": reason},
        )  # fmt: skip
        return Response(result, status=_bulk_status(result))


class MasterBulkActivateView(KindView):
    def post(self, request, company):
        kind = self.kind
        selection, _ = _selection(request, kind)

        def row(row_id, ctx):
            services.activate(ctx, kind, row_id, request=request)

        result = run_bulk(
            selection, row, request.ctx, kind.event("bulk_activated"), request=request
        )
        return Response(result)


# --- export: one subclass per kind, because a large export is re-run in a worker by class path ---


class _MasterExport(ListExportView):
    permission = "masters.view"
    kind_slug = ""

    def get_queryset(self, ctx):
        return selectors.scoped(get_kind(self.kind_slug), ctx.company)

    def row(self, obj, ctx) -> dict:
        kind = get_kind(self.kind_slug)
        return {
            "name": getattr(obj, kind.label_field),
            "code": getattr(obj, "code", ""),
            "status": obj.status.title(),
            "deactivatedAt": obj.deactivated_at,
            "deactivationReason": obj.deactivation_reason,
            "createdAt": obj.created_at,
        }


def _columns(label: str, with_code: bool) -> list[ExportColumn]:
    cols = [ExportColumn("name", label)]
    if with_code:
        cols.append(ExportColumn("code", "Code"))
    cols += [
        ExportColumn("status", "Status"),
        ExportColumn("deactivatedAt", "Deactivated at", "datetime"),
        ExportColumn("deactivationReason", "Deactivation reason"),
        ExportColumn("createdAt", "Created at", "datetime"),
    ]
    return cols


class DepartmentsExport(_MasterExport):
    kind_slug, screen = "departments", "Departments"
    columns = _columns("Name", True)
    filter_spec = selectors.filter_spec_for(KINDS["departments"])


class LocationsExport(_MasterExport):
    kind_slug, screen = "locations", "Locations"
    columns = _columns("Name", True)
    filter_spec = selectors.filter_spec_for(KINDS["locations"])


class EmploymentTypesExport(_MasterExport):
    kind_slug, screen = "employment-types", "Employment types"
    columns = _columns("Name", False)
    filter_spec = selectors.filter_spec_for(KINDS["employment-types"])


class RejectionReasonsExport(_MasterExport):
    kind_slug, screen = "rejection-reasons", "Rejection reasons"
    columns = _columns("Reason", False)
    filter_spec = selectors.filter_spec_for(KINDS["rejection-reasons"])


EXPORT_VIEWS = {
    "departments": DepartmentsExport,
    "locations": LocationsExport,
    "employment-types": EmploymentTypesExport,
    "rejection-reasons": RejectionReasonsExport,
}
