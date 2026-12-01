"""Staff file endpoints (CONTRACTS section 4.12). There are no other file URLs.

    GET  /api/v1/c/<co>/documents/<id>/view      inline
    GET  /api/v1/c/<co>/documents/<id>/download  attachment
    POST /api/v1/c/<co>/documents/<id>/printed   logs document.printed

A document of another company is a 404. The owning app decides who may see it through
``core.registries.document_access``; with no provider registered the answer is 403.
"""

from __future__ import annotations

from rest_framework.response import Response

from core import registries, storage
from core.errors import Forbidden, NotFound
from core.events import record_event
from core.models import Document
from core.views import CompanyAPIView

DENIED = "You do not have access to this file."


def _document_for(request, document_id, action: str) -> Document:
    ctx = request.ctx
    document = Document.objects.filter(pk=document_id, company=ctx.company, status="active").first()
    if document is None:
        raise NotFound("We could not find that file.")
    if not registries.document_access.check(document.owner_type, ctx, document, action):
        raise Forbidden(DENIED)
    return document


class DocumentViewView(CompanyAPIView):
    def get(self, request, company, id):
        document = _document_for(request, id, "view")
        return storage.file_response(
            document,
            disposition="inline",
            request=request,
            ctx=request.ctx,
            event_type="document.viewed",
        )


class DocumentDownloadView(CompanyAPIView):
    def get(self, request, company, id):
        document = _document_for(request, id, "download")
        return storage.file_response(
            document,
            disposition="attachment",
            request=request,
            ctx=request.ctx,
            event_type="document.downloaded",
        )


class DocumentPrintedView(CompanyAPIView):
    def post(self, request, company, id):
        document = _document_for(request, id, "print")
        record_event(
            event_type="document.printed",
            company=document.company,
            subject=document,
            request=request,
            payload={"filename": document.original_filename},
        )
        return Response(status=204)
