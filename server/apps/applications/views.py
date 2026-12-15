"""Pipeline API: one APIView per action (CONTRACTS section 3).

GET    applications                         grid (filters, sort, cursor)         read | read_panel
GET    applications/<id>                    detail (+ one contact-view event)    read | read_panel
GET    applications/<id>/other-applications  same candidate elsewhere (AS-04) read | read_panel
GET    applications/<id>/answers            submitted form, compensation hidden  read | read_panel
POST   applications/<id>/unmask-compensation {reason}                           compensation.view
POST   applications/<id>/move               {toStage}                            move
POST   applications/<id>/reject             {rejectionReasonId, ...}             reject
POST   applications/<id>/restore            {reason}                             restore
GET    applications/<id>/notes · POST       internal notes (append-only)         notes
POST   applications/<id>/tags {name} · DELETE applications/<id>/tags/<tagId>     tags
GET    tags[?include=switched-off]          active tags (+ switched-off: filter)  read | read_panel
GET    tags/admin                           every tag with uses, status          tags.manage
PATCH  tags/<id> {name}                     rename                               tags.manage
POST   tags/<id>/merge {targetId}           merge into another active tag        tags.manage
POST   tags/<id>/deactivate {reason}|activate                                    tags.manage
GET    applications/job-options             jobs for the filters                 read | read_panel
GET    applications/board/<jobId>           kanban columns                       read
GET    applications/stage-counts/<jobId>    counts per stage for the job page    read | read_panel
POST   applications/bulk/move|reject|tag    BulkResult                           move|reject|tags
GET    applications/export                  xlsx / csv, masked per viewer        export
GET    history/<subjectType>/<id>           history, gated by the registry       registry
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from apps.applications import selectors
from apps.applications.models import Application, ApplicationTag, Note
from apps.applications.scoping import get_application_for, visible_applications
from apps.applications.selectors import Viewer
from apps.applications.serializers import (
    BulkMoveInputSerializer,
    BulkRejectInputSerializer,
    BulkTagInputSerializer,
    MoveInputSerializer,
    NoteInputSerializer,
    RejectFieldsSerializer,
    RestoreInputSerializer,
    TagInputSerializer,
    TagMergeInputSerializer,
    TagReasonInputSerializer,
    TagRenameInputSerializer,
    UnmaskInputSerializer,
)
from apps.applications.services import access, moves, notes, tags
from apps.jobs.scoping import get_job_for, job_permissions, panel_jobs, visible_jobs
from core import registries
from core.bulk import ASYNC_THRESHOLD, Rejected, resolve_selection, run_bulk
from core.errors import Forbidden, NotFound, ValidationFailed
from core.events import history_for, record_event
from core.exporter import ExportColumn, ListExportView
from core.filters import apply_filters
from core.pagination import paginate
from core.permissions.drf import require_permission
from core.ratelimit import throttle
from core.views import CompanyAPIView


def _holds_or_sits_on_panel(key: str) -> type[BasePermission]:
    class HoldsOrPanel(BasePermission):
        message = "You do not have permission to do this."

        def has_permission(self, request, view) -> bool:
            ctx = request.ctx
            if ctx.has(key) or panel_jobs(ctx).exists():
                return True
            raise Forbidden(self.message)

    HoldsOrPanel.__name__ = f"HoldsOrPanel[{key}]"
    return HoldsOrPanel


# Notes are a panel-also key: staff hold it by role, a panel member on the job they sit on.
CanNotes = _holds_or_sits_on_panel("applications.notes")


class CanRead(BasePermission):
    """Panel keys are held per job (E08), never company-wide, so ``ctx.has`` cannot say whether a
    panel member may read: staff need ``applications.read``; anyone else needs a panel seat on a job
    of this company. Row visibility is then decided by the scoping selectors."""

    message = "You do not have permission to do this."

    def has_permission(self, request, view) -> bool:
        ctx = request.ctx
        if ctx.has("applications.read") or panel_jobs(ctx).exists():
            return True
        raise Forbidden(self.message)


def _detail_queryset(application_id):
    return selectors.with_related(Application.objects.filter(pk=application_id))


# --- read -------------------------------------------------------------------------------------


class ApplicationListView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanRead]

    def get(self, request, company):
        ctx = request.ctx
        viewer = Viewer(ctx)
        qs = selectors.with_related(
            apply_filters(
                selectors.readable_applications(ctx),
                request.query_params,
                selectors.filter_spec_for(ctx),
            )
        )
        page = paginate(
            qs, request.query_params, to_payload=lambda a: selectors.row_payload(a, viewer)
        )
        access.record_contact_page(ctx, page["results"], screen="Applicants", request=request)
        return Response(page)


class ApplicationDetailView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanRead]

    def get(self, request, company, id):
        ctx = request.ctx
        found = selectors.get_readable(ctx, id)
        application = _detail_queryset(found.pk).get()
        viewer = Viewer(ctx)
        payload = selectors.detail_payload(application, viewer)
        access.record_contact_viewed(ctx, application, viewer, request=request)
        return Response(payload)


class ApplicationAnswersView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanRead]

    def get(self, request, company, id):
        ctx = request.ctx
        found = selectors.get_readable(ctx, id)
        application = (
            Application.objects.select_related("job_post", "form_version").filter(pk=found.pk).get()
        )
        return Response(selectors.answers_payload(application, Viewer(ctx)))


class OtherApplicationsView(CompanyAPIView):
    """The candidate's other applications in every company (G02): AS-04 fields only. The current
    application must be visible to the viewer (else 404); every call is an event."""

    permission_classes = [*CompanyAPIView.permission_classes, CanRead]
    throttle_classes = [throttle("other-applications", "60/m")]  # audit events can't be flooded

    def get(self, request, company, id):
        ctx = request.ctx
        found = selectors.get_readable(ctx, id)
        rows = selectors.other_applications_payload(found, ctx.company.pk)
        record_event(
            event_type="applications.other_applications.viewed",
            actor=ctx.actor,
            company=ctx.company,
            subject=found,
            payload={"count": len(rows)},
            request=request,
            source=ctx.source,
        )
        return Response({"results": rows})


class UnmaskCompensationView(CompanyAPIView):
    """Returns decrypted salary answers, so the response must never be stored: this view is
    exempt from the idempotency store (a replayed request is a new, logged unmask)."""

    idempotent = False
    throttle_classes = [throttle("unmask", "10/m")]
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.compensation.view"),
    ]

    def post(self, request, company, id):
        _gate(request, id, "applications.compensation.view")
        data = UnmaskInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        result = access.unmask_compensation(
            request.ctx, id, data.validated_data["reason"], request=request
        )
        response = Response(result)
        response["Cache-Control"] = "private, no-store"
        return response


class JobOptionsView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanRead]

    def get(self, request, company):
        rows = selectors.job_options(request.ctx, search=request.query_params.get("search", ""))
        return Response({"results": rows})


class StageOptionsView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanRead]

    def get(self, request, company):
        return Response({"results": selectors.stage_options(request.ctx)})


class TagListView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanRead]

    def get(self, request, company):
        rows = selectors.tag_options(
            request.ctx,
            search=request.query_params.get("search", ""),
            include_switched_off=request.query_params.get("include") == "switched-off",
        )
        return Response({"results": rows})


class BoardView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.read"),
    ]

    def get(self, request, company, job_id):
        ctx = request.ctx
        job = get_job_for(ctx, job_id, need="applications.read")
        payload = selectors.board_payload(ctx, job, Viewer(ctx))
        cards = [card for column in payload["columns"] for card in column["cards"]]
        access.record_contact_page(ctx, cards, screen="Board", request=request)
        return Response(payload)


class StageCountsView(CompanyAPIView):
    """Stage counts of one job for the job page's tabs and funnel (U51)."""

    permission_classes = [*CompanyAPIView.permission_classes, CanRead]

    def get(self, request, company, job_id):
        ctx = request.ctx
        # One lookup: a job outside the user's scope (another company's included) is 404; then the
        # keys held on this very job decide (staff read, or the panel key of a seat on it).
        job = visible_jobs(ctx).filter(pk=job_id).first()
        if job is None:
            raise NotFound("We could not find that job.")
        keys = job_permissions(ctx, job)
        if not keys & {"applications.read", "applications.read_panel"}:
            raise Forbidden("You do not have permission to do that on this job.")
        return Response(selectors.stage_counts_payload(ctx, job))


# --- single actions ---------------------------------------------------------------------------


def _gate(request, application_id, need: str) -> None:
    """Look the application up first: an id outside the user's scope is 404 before anything about
    the body is judged (no hint to a caller who may not see it)."""
    get_application_for(request.ctx, application_id, need=need)


def _application_response(ctx, application_id) -> Response:
    application = _detail_queryset(application_id).get()
    return Response(selectors.detail_payload(application, Viewer(ctx, mask_contact=True)))


class MoveView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.move"),
    ]

    def post(self, request, company, id):
        _gate(request, id, "applications.move")
        data = MoveInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        application = moves.move_application(
            request.ctx, id, data.validated_data["to_stage"], request=request
        )
        return _application_response(request.ctx, application.pk)


def _rejection_email(data: dict) -> moves.RejectionEmail | None:
    if not data.get("send_email"):
        return None
    sender = data.get("sender_id")
    return moves.RejectionEmail(
        sender_id=str(sender) if sender else None,
        cc=list(data.get("cc") or []),
        bcc=list(data.get("bcc") or []),
    )


class RejectView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.reject"),
    ]

    def post(self, request, company, id):
        _gate(request, id, "applications.reject")
        data = RejectFieldsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        application = moves.reject_application(
            request.ctx,
            id,
            reason_id=values["rejection_reason_id"],
            comment=values.get("comment", ""),
            email=_rejection_email(values),
            request=request,
        )
        return _application_response(request.ctx, application.pk)


class RestoreView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.restore"),
    ]

    def post(self, request, company, id):
        _gate(request, id, "applications.restore")
        data = RestoreInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        application = moves.restore_application(
            request.ctx, id, reason=data.validated_data["reason"], request=request
        )
        return _application_response(request.ctx, application.pk)


# --- notes and tags ---------------------------------------------------------------------------


def _note_payload(note: Note) -> dict:
    return {
        "id": str(note.pk),
        "body": note.body,
        "author": {"id": str(note.author_id), "name": note.author.full_name},
        "created_at": selectors._iso(note.created_at),
    }


class NotesView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanNotes]

    def get(self, request, company, id):
        application = get_application_for(request.ctx, id, need="applications.notes")
        rows = (
            Note.objects.filter(application=application)
            .select_related("author")
            .order_by("-created_at", "-id")
        )
        return Response({"results": [_note_payload(n) for n in rows]})

    def post(self, request, company, id):
        _gate(request, id, "applications.notes")
        data = NoteInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        note = notes.add_note(request.ctx, id, data.validated_data["body"], request=request)
        note = Note.objects.select_related("author").get(pk=note.pk)
        return Response(_note_payload(note), status=201)


class ApplicationTagsView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.tags"),
    ]

    def post(self, request, company, id):
        _gate(request, id, "applications.tags")
        data = TagInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        notes.add_tag(request.ctx, id, data.validated_data["name"], request=request)
        return Response({"tags": _tags_of(id)}, status=201)


class ApplicationTagDetailView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.tags"),
    ]

    def delete(self, request, company, id, tag_id):
        notes.remove_tag(request.ctx, id, tag_id, request=request)
        return Response({"tags": _tags_of(id)})


def _tags_of(application_id) -> list[dict]:
    rows = ApplicationTag.objects.filter(application_id=application_id).select_related("tag")
    return sorted(
        (
            {"id": str(r.tag_id), "name": r.tag.name, "active": r.tag.status == "active"}
            for r in rows
        ),
        key=lambda t: t["name"].lower(),
    )


# --- tags admin (applications.tags.manage) -----------------------------------------------------

CanManageTags = require_permission("applications.tags.manage")


class TagAdminListView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManageTags]

    def get(self, request, company):
        qs = apply_filters(
            selectors.tag_admin_queryset(request.ctx),
            request.query_params,
            selectors.TAG_ADMIN_SPEC,
        )
        return Response(
            paginate(
                qs,
                request.query_params,
                to_payload=lambda t: selectors.tag_admin_payload(t, uses=t.uses),
            )
        )


class TagDetailView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManageTags]

    def patch(self, request, company, id):
        data = TagRenameInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tag = tags.rename(request.ctx, id, data.validated_data["name"], request=request)
        return Response(_tag_response(request, tag))


class TagMergeView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManageTags]

    def post(self, request, company, id):
        data = TagMergeInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tag = tags.merge(request.ctx, id, data.validated_data["target_id"], request=request)
        return Response(_tag_response(request, tag))


class TagDeactivateView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManageTags]

    def post(self, request, company, id):
        data = TagReasonInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tag = tags.deactivate(request.ctx, id, data.validated_data["reason"], request=request)
        return Response(_tag_response(request, tag))


class TagActivateView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManageTags]

    def post(self, request, company, id):
        tag = tags.activate(request.ctx, id, request=request)
        return Response(_tag_response(request, tag))


def _tag_response(request, tag) -> dict:
    row = selectors.tag_admin_queryset(request.ctx).get(pk=tag.pk)
    return selectors.tag_admin_payload(row, uses=row.uses)


# --- bulk -------------------------------------------------------------------------------------


def _selection(request, serializer_class, need: str) -> tuple[list, dict]:
    body = serializer_class(data=request.data)
    body.is_valid(raise_exception=True)
    data = body.validated_data
    selection = resolve_selection(
        {k: data[k] for k in ("ids", "filter") if k in data},
        queryset=visible_applications(request.ctx, need=need),
        spec=selectors.filter_spec_for(request.ctx),
    )
    # The reason, sender and request travel with the row function, which a worker could not carry,
    # so a bulk move or reject is always handled inside the request.
    if len([s for s in selection if not isinstance(s, Rejected)]) > ASYNC_THRESHOLD:
        raise ValidationFailed(
            f"Select at most {ASYNC_THRESHOLD} rows at a time.", code="TOO_MANY_ROWS"
        )
    return selection, data


class BulkMoveView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.move"),
    ]

    def post(self, request, company):
        selection, data = _selection(request, BulkMoveInputSerializer, "applications.move")
        to_stage = data["to_stage"]

        def row(application_id, ctx):
            moves.move_application(ctx, application_id, to_stage, request=request)

        return Response(
            run_bulk(
                selection,
                row,
                request.ctx,
                "applications.application.bulk_moved",
                request=request,
                extra={"to_stage": to_stage},
            )
        )


class BulkRejectView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.reject"),
    ]

    def post(self, request, company):
        selection, data = _selection(request, BulkRejectInputSerializer, "applications.reject")
        email = _rejection_email(data)

        def row(application_id, ctx):
            moves.reject_application(
                ctx,
                application_id,
                reason_id=data["rejection_reason_id"],
                comment=data.get("comment", ""),
                email=email,
                request=request,
            )

        return Response(
            run_bulk(
                selection,
                row,
                request.ctx,
                "applications.application.bulk_rejected",
                request=request,
                extra={
                    "rejection_reason_id": str(data["rejection_reason_id"]),
                    "email": email is not None,
                },
            )
        )


class BulkTagView(CompanyAPIView):
    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("applications.tags"),
    ]

    def post(self, request, company):
        selection, data = _selection(request, BulkTagInputSerializer, "applications.tags")
        name = notes.clean_tag_name(data["name"])
        notes.check_tag_addable(request.ctx, name)  # a switched-off tag fails once, up front

        def row(application_id, ctx):
            notes.add_tag(ctx, application_id, name, request=request)

        return Response(
            run_bulk(
                selection,
                row,
                request.ctx,
                "applications.application.bulk_tagged",
                request=request,
                extra={"tag": name},
            )
        )


# --- export -----------------------------------------------------------------------------------

EXPORT_COLUMNS = [
    ExportColumn("number", "Application no."),
    ExportColumn("candidateName", "Candidate"),
    ExportColumn("email", "Email"),
    ExportColumn("phone", "Phone"),
    ExportColumn("job", "Job"),
    ExportColumn("department", "Department"),
    ExportColumn("stage", "Stage"),
    ExportColumn("applied", "Applied on", "date"),
    ExportColumn("knockout", "Knockout flags"),
    ExportColumn("tags", "Tags"),
    ExportColumn("rejectionReason", "Rejection reason"),
]
CONTACT_COLUMNS = {"email", "phone"}


def export_phone(value: str) -> str:
    """``+919876543210`` -> ``(+91) 9876543210``. The exporter defuses any text that starts with
    ``+`` by prefixing an apostrophe, which Excel would show; a leading bracket is not a formula."""
    if not value.startswith("+"):
        return value
    if " " in value:  # a masked value: "+91 ••••• 43210"
        code, rest = value.split(" ", 1)
        return f"({code}) {rest}"
    import phonenumbers

    try:
        parsed = phonenumbers.parse(value, None)
    except phonenumbers.NumberParseException:
        return f"({value})"
    return f"(+{parsed.country_code}) {parsed.national_number}"


class ApplicationsExport(ListExportView):
    """Visible columns, masked for the viewer. Never compensation, never notes (D10, C12).

    One ``pii.contact_viewed`` event when the file carries unmasked contact columns."""

    permission = "applications.export"
    screen = "Applicants"
    columns = EXPORT_COLUMNS

    def get_queryset(self, ctx):
        return visible_applications(ctx, need="applications.export")

    def queryset_for(self, ctx, params):
        return apply_filters(self.get_queryset(ctx), params, selectors.filter_spec_for(ctx))

    def row(self, obj, ctx, viewer: Viewer | None = None) -> dict:
        viewer = viewer or Viewer(ctx)
        row = selectors.row_payload(obj, viewer)
        flags = "; ".join(f["label"] for f in row["knockout_flags"] if f.get("label"))
        reason = row["rejection_reason"]
        return {
            "number": row["number"],
            "candidateName": row["candidate_name"],
            "email": row["email"],
            "phone": export_phone(row["phone"]),
            "job": row["job_title"],
            "department": row["department_name"],
            "stage": row["stage_label"],
            "applied": row["applied_at"],
            "knockout": flags,
            "tags": ", ".join(t["name"] for t in row["tags"]),
            "rejectionReason": reason["label"] if reason else "",
        }

    def build_rows(self, ctx, params):
        viewer = Viewer(ctx)
        wanted = {c.key for c in self.selected_columns(params)}
        qs = selectors.with_related(self.queryset_for(ctx, params))
        if wanted & CONTACT_COLUMNS and ctx.has(selectors.CONTACT_KEY):
            from core.events import record_event

            record_event(
                event_type="pii.contact_viewed",
                actor=ctx.actor,
                company=ctx.company,
                request=getattr(self, "request", None),
                source=ctx.source,
                payload={"fields": sorted(wanted & CONTACT_COLUMNS), "screen": self.screen},
            )
        for obj in qs.iterator(chunk_size=500):
            yield self.row(obj, ctx, viewer)


# --- history ----------------------------------------------------------------------------------


class HistoryView(CompanyAPIView):
    """Generic: the registry entry of ``subject_type`` gates the call and filters the lines."""

    def get(self, request, company, subject_type, id):
        entry = registries.history_subjects.get(subject_type)
        can_view = getattr(entry, "can_view", entry)
        if can_view is None or not can_view(request.ctx, id):
            raise NotFound("We could not find that record.")
        items = history_for(
            subject_type=getattr(entry, "event_subject_type", subject_type),
            subject_id=id,
            company_id=request.ctx.company.pk,
        )
        if hasattr(entry, "filter"):
            items = entry.filter(items, request.ctx)
        return Response({"results": items})
