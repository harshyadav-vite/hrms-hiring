"""Blacklist API (AS-10: mounted under the company, entries are global, K01).

GET  blacklist                          list (search, filters, sort, cursor)     blacklist.manage
POST blacklist                          add {email?, phone?, reason, note}       blacklist.manage
                                        or {applicationId, reason, note}
POST blacklist/<id>/remove              {reason}                                 blacklist.manage
GET  blacklist/<id>/open-applications   open applications of that contact        blacklist.manage
POST blacklist/bulk/remove              {ids|filter, reason} -> BulkResult       blacklist.manage
GET  blacklist/export                   xlsx or csv of the filtered list         blacklist.manage
"""

from __future__ import annotations

from rest_framework.response import Response

from apps.blacklist import selectors, services
from apps.blacklist.serializers import (
    AddInputSerializer,
    BulkRemoveInputSerializer,
    ReasonInputSerializer,
)
from core.bulk import ASYNC_THRESHOLD, Rejected, resolve_selection, run_bulk
from core.errors import ValidationFailed
from core.exporter import ExportColumn, ListExportView
from core.filters import apply_filters
from core.pagination import paginate
from core.permissions.drf import require_permission
from core.views import CompanyAPIView

CanManage = require_permission("blacklist.manage")


class BlacklistView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]


class BlacklistListCreateView(BlacklistView):
    def get(self, request, company):
        qs = selectors.entries()
        to_payload = selectors.to_payload
        application_id = request.query_params.get("applicationId")
        if application_id:
            from apps.applications.scoping import get_application_for

            application = get_application_for(request.ctx, application_id, need="applications.read")
            qs = selectors.matching_application(qs, application)

            def to_payload(entry, application=application):
                return {
                    **selectors.to_payload(entry),
                    "matched_by": selectors.matched_by_payload(entry, application),
                }

        qs = apply_filters(qs, request.query_params, selectors.FILTER_SPEC)
        return Response(paginate(qs, request.query_params, to_payload=to_payload))

    def post(self, request, company):
        data = AddInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        ctx = request.ctx
        if values.get("application_id"):
            entry, _ = services.add_for_application(
                ctx,
                values["application_id"],
                reason=values.get("reason"),
                note=values.get("note"),
                request=request,
            )
        else:
            entry, _ = services.add_entry(
                ctx,
                email=values.get("email"),
                phone=values.get("phone"),
                reason=values.get("reason"),
                note=values.get("note"),
                request=request,
            )
        opened = selectors.open_applications_payload(entry, ctx)
        payload = selectors.to_payload(entry)
        payload["open_applications"] = len(opened["results"])
        payload["other_company_open_applications"] = opened["other_company_count"]
        return Response(payload, status=201)


class BlacklistRemoveView(BlacklistView):
    def post(self, request, company, id):
        data = ReasonInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        entry = services.remove_entry(
            request.ctx, id, data.validated_data.get("reason"), request=request
        )
        return Response(selectors.to_payload(entry))


class BlacklistOpenApplicationsView(BlacklistView):
    def get(self, request, company, id):
        entry = selectors.get_entry(id)
        return Response(selectors.open_applications_payload(entry, request.ctx))


class BlacklistBulkRemoveView(BlacklistView):
    def post(self, request, company):
        body = BulkRemoveInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        selection = resolve_selection(
            {k: data[k] for k in ("ids", "filter") if k in data},
            queryset=selectors.entries(),
            spec=selectors.FILTER_SPEC,
        )
        # The reason and the request travel with the row function, which a worker could not
        # carry, so a bulk removal is always handled in the request.
        if len([s for s in selection if not isinstance(s, Rejected)]) > ASYNC_THRESHOLD:
            raise ValidationFailed(
                f"Select at most {ASYNC_THRESHOLD} rows at a time.", code="TOO_MANY_ROWS"
            )
        reason = services.clean_reason_text(data.get("reason"))

        def row(row_id, ctx):
            services.remove_entry(ctx, row_id, reason, request=request)

        result = run_bulk(
            selection, row, request.ctx, "blacklist.entry.bulk_removed",
            request=request, extra={"reason": reason},
        )  # fmt: skip
        return Response(result)


class BlacklistExport(ListExportView):
    """Masked values only (D10): the hashes are never exported."""

    permission = "blacklist.manage"
    screen = "Blacklist"
    filter_spec = selectors.FILTER_SPEC
    columns = [
        ExportColumn("emailMasked", "Email (masked)"),
        ExportColumn("phoneMasked", "Phone (masked)"),
        ExportColumn("reasonLabel", "Reason"),
        ExportColumn("note", "Note"),
        ExportColumn("addedInCompany", "Added in company"),
        ExportColumn("addedBy", "Added by"),
        ExportColumn("addedAt", "Added at", "datetime"),
        ExportColumn("status", "Status"),
        ExportColumn("removedAt", "Removed at", "datetime"),
        ExportColumn("removedBy", "Removed by"),
        ExportColumn("removeReason", "Removal reason"),
    ]

    def get_queryset(self, ctx):
        return selectors.entries()

    def row(self, obj, ctx) -> dict:
        p = selectors.to_payload(obj)
        return {
            "emailMasked": p["email_masked"],
            "phoneMasked": p["phone_masked"],
            "reasonLabel": p["reason_label"],
            "note": p["note"],
            "addedInCompany": p["added_in_company"]["name"],
            "addedBy": (p["added_by"] or {}).get("name", ""),
            "addedAt": p["added_at"],
            "status": "Active" if p["active"] else "Removed",
            "removedAt": p["removed_at"],
            "removedBy": (p["removed_by"] or {}).get("name", ""),
            "removeReason": p["remove_reason"],
        }
