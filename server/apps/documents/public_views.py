"""Candidate endpoints of the document request (U22 C2), all under the status link:

GET  applications/<token>/documents                          the ``documents`` section payload
POST applications/<token>/documents/uploads                  multipart {itemId, file}
POST applications/<token>/documents/items/<itemId>/value     {value}
POST applications/<token>/documents/items/<itemId>/remove-file {documentId}
GET  applications/<token>/documents/files/<documentId>       the candidate's own file
POST applications/<token>/documents/submit

Same gate as the status page: the token finds the application (unknown token is one 404, whatever
the reason) and the browser must be trusted for the candidate's email (cookie ``hrms_cd``) or the
answer is 401 ``OTP_REQUIRED``. The request, item and file always come from the application behind
the token, never from a client id alone. Every response is built field by field (no staff names).
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.applications.models import Application
from apps.candidates import access
from apps.candidates.access import ProblemExtrasMixin
from apps.candidates.kernel import application_for_status_token
from apps.documents import candidate_service
from apps.forms.limits import BodyCapMixin
from core import storage
from core.errors import NotFound
from core.masking import mask_email
from core.ratelimit import check_or_raise, client_ip
from core.views import PublicAPIView

HOUR = 3600
MISSES_PER_IP_PER_HOUR = 30  # wrong status links per address: stops guessing
UPLOADS_PER_IP_PER_HOUR = 60
MAX_UPLOAD_BODY = 11 * 1024 * 1024  # a 10 MB file plus the form wrapper
INLINE_KINDS = {"application/pdf", "image/jpeg", "image/png"}  # DOCX/XLSX are download-only


def application_or_404(request, token: str) -> Application:
    application = application_for_status_token(token)
    if application is None:
        check_or_raise(
            f"docs:miss:{client_ip(request) or 'unknown'}",
            limit=MISSES_PER_IP_PER_HOUR,
            window_seconds=HOUR,
        )
        raise NotFound("We could not find that status link.")
    return application


def trusted_application(request, token: str) -> Application:
    application = application_or_404(request, token)
    candidate = application.candidate
    access.require_trusted_device(
        request, candidate.email_hash, masked_email=mask_email(candidate.email)
    )
    return application


class _Base(ProblemExtrasMixin, PublicAPIView):
    """Outside the Idempotency-Key store (CONTRACTS 4.9 exemption, as the status withdraw, AS-206):
    that store keeps the request path for 24 hours and the path holds the raw status token. The
    state machine is the guard instead: a second submit is 409, an upload beyond the item's file
    count is ``FILE_TOO_MANY``, a verified item is ``STATE_NOT_ALLOWED``."""

    idempotent = False


class DocumentsSectionView(_Base):
    def get(self, request, token):
        application = trusted_application(request, token)
        payload = candidate_service.section(application)
        if payload is None:
            raise NotFound("No documents have been requested.")
        return Response(payload)


class UploadInputSerializer(serializers.Serializer):
    item_id = serializers.CharField(max_length=60)
    file = serializers.FileField(allow_empty_file=True, max_length=300)


class DocumentUploadView(BodyCapMixin, _Base):
    max_body_bytes = MAX_UPLOAD_BODY

    def post(self, request, token):
        application = trusted_application(request, token)
        access.require_company_active_for_write(application)
        check_or_raise(
            f"docs:upload:{client_ip(request) or 'unknown'}",
            limit=UPLOADS_PER_IP_PER_HOUR,
            window_seconds=HOUR,
        )
        data = UploadInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        payload = candidate_service.upload_file(
            application,
            item_id=data.validated_data["item_id"],
            upload=data.validated_data["file"],
            request=request,
        )
        return Response(payload, status=201)


class AnswerInputSerializer(serializers.Serializer):
    value = serializers.JSONField(allow_null=True, required=False)


class ItemAnswerView(_Base):
    def post(self, request, token, item_id):
        application = trusted_application(request, token)
        access.require_company_active_for_write(application)
        data = AnswerInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        payload = candidate_service.save_answer(
            application,
            item_id=item_id,
            value=data.validated_data.get("value"),
            request=request,
        )
        return Response(payload)


class RemoveFileInputSerializer(serializers.Serializer):
    document_id = serializers.CharField(max_length=64)


class RemoveFileView(_Base):
    def post(self, request, token, item_id):
        application = trusted_application(request, token)
        access.require_company_active_for_write(application)
        data = RemoveFileInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        payload = candidate_service.remove_file(
            application,
            item_id=item_id,
            document_id=data.validated_data["document_id"],
            request=request,
        )
        return Response(payload)


class SubmitView(_Base):
    def post(self, request, token):
        application = trusted_application(request, token)
        access.require_company_active_for_write(application)
        return Response(candidate_service.submit(application, request=request))


class OwnFileView(_Base):
    """The candidate's own file, through the audited core response (``document.viewed``)."""

    def get(self, request, token, document_id):
        application = trusted_application(request, token)
        document = candidate_service.own_document(application, document_id)
        disposition = "inline" if document.content_type in INLINE_KINDS else "attachment"
        return storage.file_response(
            document,
            disposition=disposition,
            request=request,
            event_type="document.viewed" if disposition == "inline" else "document.downloaded",
        )


__all__ = [
    "DocumentUploadView",
    "DocumentsSectionView",
    "ItemAnswerView",
    "OwnFileView",
    "RemoveFileView",
    "SubmitView",
]
