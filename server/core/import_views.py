"""Generic import endpoints (CONTRACTS section 4.18), company and global scope.

GET  .../imports/<entity>/schema      columns, types, allowed values
GET  .../imports/<entity>/template    .xlsx to fill in
POST .../imports/<entity>/parse       multipart file -> headers + rows
POST .../imports/<entity>/validate    rows -> batch + per-row status
POST .../imports/<entity>/commit      batch + row indexes -> created / skipped / failed
"""

from __future__ import annotations

import hashlib

from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.response import Response

from core import importer
from core.errors import Forbidden, ValidationFailed
from core.ratelimit import throttle
from core.views import CompanyAPIView, GlobalAPIView

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DENIED = "You do not have permission to import this."


class ValidateInputSerializer(serializers.Serializer):
    filename = serializers.CharField(max_length=255, allow_blank=True, default="")
    # Ignored: the server computes the batch checksum itself. Kept so existing clients still work.
    checksum = serializers.RegexField(r"^[A-Za-z0-9]{8,128}$", required=False)
    rows = serializers.ListField(child=serializers.DictField(), allow_empty=False)


class CommitInputSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField()
    row_indexes = serializers.ListField(
        child=serializers.IntegerField(min_value=0), allow_empty=False, max_length=importer.MAX_ROWS
    )


class _ImportScope:
    scope = "company"

    def spec_for(self, request, entity: str) -> importer.ImportSpec:
        spec = importer.get_spec(entity, self.scope)
        if self.scope == "company":
            if not request.ctx.has(spec.permission):
                raise Forbidden(DENIED)
        elif not request.user.is_technical_admin:
            raise Forbidden(DENIED)
        return spec

    def import_ctx(self, request):
        if self.scope == "company":
            return request.ctx
        return _GlobalContext(request.user)


class _GlobalContext:
    """Minimal stand-in for CompanyContext for global-scope imports (no company)."""

    company = None
    source = "api"

    def __init__(self, user) -> None:
        self.user = user
        self.membership = None
        self.roles = frozenset({"technical_admin"})
        self.department_ids = frozenset()
        self.is_technical_admin = True

    def has(self, key: str) -> bool:
        return True

    @property
    def perms(self):
        from core.permissions import registry

        return registry.PERMISSION_KEYS

    @property
    def actor(self):
        return self.user


def _make_views(base, scope: str):
    class Schema(_ImportScope, base):
        def get(self, request, entity, **kwargs):
            spec = self.spec_for(request, entity)
            return Response(importer.schema_payload(spec, self.import_ctx(request)))

    class Template(_ImportScope, base):
        def get(self, request, entity, **kwargs):
            spec = self.spec_for(request, entity)
            data = importer.build_template(spec, self.import_ctx(request))
            response = HttpResponse(data, content_type=XLSX)
            response["Content-Disposition"] = f'attachment; filename="{spec.entity}-template.xlsx"'
            response["Cache-Control"] = "private, no-store"
            return response

    class Parse(_ImportScope, base):
        throttle_classes = [throttle("import-parse", "10/m")]

        def post(self, request, entity, **kwargs):
            spec = self.spec_for(request, entity)
            upload = request.FILES.get("file")
            if upload is None:
                raise ValidationFailed(
                    "Choose a file to upload.", field_errors={"file": ["Choose a file."]}
                )
            if upload.size > importer.MAX_FILE_BYTES:
                raise ValidationFailed("That file is larger than 5 MB.", code="FILE_TOO_LARGE")
            content = upload.read()
            parsed = importer.parse_upload(upload.name, content, spec)
            parsed["checksum"] = hashlib.sha256(content).hexdigest()  # informational
            return Response(parsed)

    class Validate(_ImportScope, base):
        def post(self, request, entity, **kwargs):
            spec = self.spec_for(request, entity)
            data = ValidateInputSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            ctx = self.import_ctx(request)
            batch = importer.validate_batch(
                spec,
                ctx,
                filename=data.validated_data["filename"],
                rows=data.validated_data["rows"],
            )
            return Response(
                {
                    "batch_id": str(batch.id),
                    "checksum": batch.checksum,
                    "rows": [
                        {
                            "index": r["index"],
                            "status": r["status"],
                            "errors": r.get("errors") or {},
                            # only when an import spec flags something it will change
                            **({"warnings": r["warnings"]} if r.get("warnings") else {}),
                        }
                        for r in batch.rows
                    ],
                }
            )

    class Commit(_ImportScope, base):
        throttle_classes = [throttle("import-commit", "10/m")]

        def post(self, request, entity, **kwargs):
            spec = self.spec_for(request, entity)
            data = CommitInputSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            result = importer.commit_batch(
                spec,
                self.import_ctx(request),
                batch_id=data.validated_data["batch_id"],
                row_indexes=data.validated_data["row_indexes"],
            )
            return Response(result)

    for view in (Schema, Template, Parse, Validate, Commit):
        view.scope = scope
    return Schema, Template, Parse, Validate, Commit


CompanySchema, CompanyTemplate, CompanyParse, CompanyValidate, CompanyCommit = _make_views(
    CompanyAPIView, "company"
)
GlobalSchema, GlobalTemplate, GlobalParse, GlobalValidate, GlobalCommit = _make_views(
    GlobalAPIView, "global"
)
