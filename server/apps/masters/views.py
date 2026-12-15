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
GET   masters/skills/unlisted          skills on jobs that are not in the list      masters.view
POST  masters/skills/bulk-create       {names} add several skills                   masters.manage
GET   masters/answer-lists/<id>/items  the ordered items                            masters.view
PUT   masters/answer-lists/<id>/items  {items, expectedUpdatedAt?} replace them     masters.manage

Kinds: departments, locations, employment-types, rejection-reasons, skills, qualifications,
answer-lists, reasons (filter ?category=), signatories. Extra fields per kind come from
``kinds.ExtraField``; the input serializer for each kind is generated from it.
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


class _Scalar(serializers.Field):
    """A string or a whole number as sent; the service checks it and gives the friendly error."""

    def to_internal_value(self, data):
        if data is None or isinstance(data, bool) or not isinstance(data, (str, int)):
            if data is None:
                return None
            raise serializers.ValidationError("Enter text or a number.")
        if isinstance(data, str) and len(data) > 2000:
            raise serializers.ValidationError("That is too long.")
        return data

    def to_representation(self, value):  # pragma: no cover - input only
        return value


_INPUT_SERIALIZERS: dict[str, type[serializers.Serializer]] = {}


def input_serializer(kind: Kind) -> type[serializers.Serializer]:
    """Explicit fields only (no mass assignment): the label, the code and the kind's extras."""
    cached = _INPUT_SERIALIZERS.get(kind.slug)
    if cached is None:
        fields: dict[str, serializers.Field] = {kind.label_field: _Text(required=False)}
        if kind.has_code:
            fields["code"] = _Text(required=False)
        for extra in kind.extra_fields:
            fields[extra.name] = (
                _Scalar(required=False, allow_null=True)
                if extra.type == "int"
                else _Text(required=False)
            )
        cached = type(
            f"{kind.entity.title().replace('_', '')}Input", (serializers.Serializer,), fields
        )
        _INPUT_SERIALIZERS[kind.slug] = cached
    return cached


class _UpdateMixin(serializers.Serializer):
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


_UPDATE_SERIALIZERS: dict[str, type[serializers.Serializer]] = {}


def update_serializer(kind: Kind) -> type[serializers.Serializer]:
    cached = _UPDATE_SERIALIZERS.get(kind.slug)
    if cached is None:
        cached = type(
            f"{kind.entity.title().replace('_', '')}Update",
            (input_serializer(kind), _UpdateMixin),
            {},
        )
        _UPDATE_SERIALIZERS[kind.slug] = cached
    return cached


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
        data = input_serializer(kind)(data=request.data)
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
        data = update_serializer(kind)(data=request.data)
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
        row = {
            "name": getattr(obj, kind.label_field),
            "code": getattr(obj, "code", ""),
            "status": obj.status.title(),
            "deactivatedAt": obj.deactivated_at,
            "deactivationReason": obj.deactivation_reason,
            "createdAt": obj.created_at,
        }
        for extra in kind.extra_fields:
            row[extra.name] = extra.display(getattr(obj, extra.name))
        if kind.children is not None:
            row["itemCount"] = getattr(obj, "item_count", 0)
        return row


def _columns(kind: Kind) -> list[ExportColumn]:
    cols = [ExportColumn("name", kind.label_title)]
    if kind.has_code:
        cols.append(ExportColumn("code", "Code"))
    for extra in kind.extra_fields:
        cols.append(
            ExportColumn(extra.name, extra.title, "number" if extra.type == "int" else "text")
        )
    if kind.children is not None:
        cols.append(ExportColumn("itemCount", "Items", "number"))
    cols += [
        ExportColumn("status", "Status"),
        ExportColumn("deactivatedAt", "Deactivated at", "datetime"),
        ExportColumn("deactivationReason", "Deactivation reason"),
        ExportColumn("createdAt", "Created at", "datetime"),
    ]
    return cols


def _export_class(kind: Kind) -> type[_MasterExport]:
    """``DepartmentsExport``, ``SkillsExport``, ... set on this module so a worker can import it."""
    name = kind.slug.title().replace("-", "") + "Export"
    cls = type(
        name,
        (_MasterExport,),
        {
            "__module__": __name__,
            "kind_slug": kind.slug,
            "screen": kind.plural_title,
            "columns": _columns(kind),
            "filter_spec": selectors.filter_spec_for(kind),
        },
    )
    globals()[name] = cls
    return cls


EXPORT_VIEWS = {slug: _export_class(kind) for slug, kind in KINDS.items()}


# --- V1.6 extras: answer-list items, skills not yet in the list, add several skills ----------


class _ItemInput(serializers.Serializer):
    items = serializers.ListField(
        child=serializers.DictField(
            child=serializers.CharField(allow_blank=True, allow_null=True, max_length=2000),
            allow_empty=True,
        ),
        allow_empty=True,
        # no max_length: the service answers with the friendly TOO_MANY_ITEMS; the request body
        # size limit already bounds the work
    )
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


def _items_payload(obj, items) -> dict:
    return {
        "id": str(obj.pk),
        "updated_at": obj.updated_at,
        "items": [{"id": str(i.pk), "label": i.label, "position": i.position} for i in items],
    }


class MasterItemsView(KindView):
    def get(self, request, company, id):
        obj, items = services.get_items(self.kind, request.ctx.company, id)
        return Response(_items_payload(obj, items))

    def put(self, request, company, id):
        data = _ItemInput(data=request.data)
        data.is_valid(raise_exception=True)
        obj, items = services.replace_items(
            request.ctx,
            self.kind,
            id,
            data.validated_data["items"],
            expected_updated_at=data.validated_data.get("expected_updated_at"),
            request=request,
        )
        return Response(_items_payload(obj, items))


class SkillsUnlistedView(KindView):
    kind_slug = "skills"

    def get(self, request, company):
        """The names are for people who can add them; viewers get the count only."""
        data = selectors.unlisted_skills(request.ctx.company)
        if not request.ctx.has("masters.manage"):
            data = {**data, "results": []}
        return Response(data)


class _BulkNames(serializers.Serializer):
    names = serializers.ListField(
        child=serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=500),
        allow_empty=True,  # more than 100 names: the service answers TOO_MANY_ROWS
    )


class SkillsBulkCreateView(KindView):
    kind_slug = "skills"

    def post(self, request, company):
        data = _BulkNames(data=request.data)
        data.is_valid(raise_exception=True)
        result = services.bulk_add_skills(
            request.ctx, data.validated_data["names"], request=request
        )
        return Response(result)
