"""Staff endpoints of the document request (U22).

GET  applications/<id>/document-request/eligibility   documents.request
POST applications/<id>/document-requests              documents.request  (schema?, dueDate?, ...)
POST applications/document-requests/bulk              documents.request  -> BulkResult
GET  applications/<id>/document-request               documents.view (panel too) {request|null}
POST document-submissions/<id>/verify                 documents.verify
POST document-submissions/<id>/send-back              documents.verify   {reason}
POST document-requests/<id>/return                    documents.verify   {senderId?, cc?, bcc?}
POST document-requests/<id>/cancel                    documents.cancel   {reason}
"""

from __future__ import annotations

from rest_framework.response import Response

from apps.applications import selectors as application_selectors
from apps.applications.scoping import get_application_for, visible_applications
from apps.documents import payloads, request_service, review_service, selectors
from apps.documents.serializers import (
    BulkRequestInputSerializer,
    ReasonInputSerializer,
    RequestInputSerializer,
    SendFieldsSerializer,
)
from apps.forms.limits import BodyCapMixin
from apps.jobs.scoping import panel_jobs
from core.bulk import ASYNC_THRESHOLD, Rejected, resolve_selection, run_bulk
from core.errors import Forbidden, ValidationFailed
from core.permissions.drf import require_permission
from core.views import CompanyAPIView


def _perm(key: str):
    return [*CompanyAPIView.permission_classes, require_permission(key)]


def _send_args(data: dict) -> dict:
    return {
        "sender_id": data.get("sender_id"),
        "cc": data.get("cc") or [],
        "bcc": data.get("bcc") or [],
    }


class EligibilityView(CompanyAPIView):
    permission_classes = _perm("documents.request")

    def get(self, request, company, id):
        application_id = id
        return Response(request_service.eligibility(request.ctx, application_id))


class RequestCreateView(BodyCapMixin, CompanyAPIView):
    permission_classes = _perm("documents.request")

    def post(self, request, company, id):
        application_id = id
        data = RequestInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        created = request_service.create_request(
            request.ctx,
            application_id,
            schema=values.get("schema"),
            due_date=values.get("due_date"),
            request=request,
            **_send_args(values),
        )
        return Response(payloads.staff_request_payload(created), status=201)


def _bulk_row(application_id, ctx, *, request=None, **params):
    request_service.create_request(ctx, application_id, request=request, **params)


class RequestBulkView(BodyCapMixin, CompanyAPIView):
    permission_classes = _perm("documents.request")

    def post(self, request, company):
        body = BulkRequestInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        selection = resolve_selection(
            {k: data[k] for k in ("ids", "filter") if k in data},
            queryset=visible_applications(request.ctx, need="documents.request"),
            spec=application_selectors.filter_spec_for(request.ctx),
        )
        if len([s for s in selection if not isinstance(s, Rejected)]) > ASYNC_THRESHOLD:
            raise ValidationFailed(
                f"Select at most {ASYNC_THRESHOLD} rows at a time.", code="TOO_MANY_ROWS"
            )
        params = {**_send_args(data), "due_date": data.get("due_date")}
        return Response(
            run_bulk(
                selection,
                _bulk_row,
                request.ctx,
                "documents.request.bulk_created",
                request=request,
                params=params,
                extra={"due_date": str(data["due_date"]) if data.get("due_date") else None},
            )
        )


class CurrentRequestView(CompanyAPIView):
    """Panel members read it too: access is decided by ``get_application_for``, not a role key."""

    def get(self, request, company, id):
        application_id = id
        ctx = request.ctx
        if not (ctx.has("documents.view") or panel_jobs(ctx).exists()):
            raise Forbidden("You do not have permission to do this.")
        application = get_application_for(ctx, application_id, need="documents.view")
        return Response(payloads.staff_current_payload(selectors.current_request(application.pk)))


class VerifyItemView(CompanyAPIView):
    permission_classes = _perm("documents.verify")

    def post(self, request, company, id):
        submission_id = id
        doc_request = review_service.verify_item(request.ctx, submission_id, request=request)
        return Response(payloads.staff_request_payload(doc_request))


class SendBackItemView(CompanyAPIView):
    permission_classes = _perm("documents.verify")

    def post(self, request, company, id):
        submission_id = id
        # scope first: another company's or an invisible item is 404 whatever the body holds
        review_service.get_submission_for(request.ctx, submission_id, need="documents.verify")
        data = ReasonInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        doc_request = review_service.send_back_item(
            request.ctx, submission_id, reason=data.validated_data["reason"], request=request
        )
        return Response(payloads.staff_request_payload(doc_request))


class ReturnRequestView(CompanyAPIView):
    permission_classes = _perm("documents.verify")

    def post(self, request, company, id):
        request_id = id
        # scope first: another company's or an invisible request is 404 whatever the body holds
        request_service.get_request_for(request.ctx, request_id, need="documents.verify")
        data = SendFieldsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        doc_request = review_service.return_request(
            request.ctx, request_id, request=request, **_send_args(data.validated_data)
        )
        return Response(payloads.staff_request_payload(doc_request))


class CancelRequestView(CompanyAPIView):
    permission_classes = _perm("documents.cancel")

    def post(self, request, company, id):
        request_id = id
        # scope first: another company's or an invisible request is 404 whatever the body holds
        request_service.get_request_for(request.ctx, request_id, need="documents.cancel")
        data = ReasonInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        doc_request = request_service.cancel_request(
            request.ctx, request_id, reason=data.validated_data["reason"], request=request
        )
        return Response(payloads.staff_request_payload(doc_request))
