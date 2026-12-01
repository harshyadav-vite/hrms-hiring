"""Users admin API (brief C4). Every endpoint needs ``users.manage`` (technical admin only).

The users list is global (no company in the path), so the shared company-scoped export view and
bulk context do not fit: the export and the bulk run below are built on the same core builders
with a company-less context.
"""

from __future__ import annotations

import dataclasses

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts import user_queries
from apps.accounts.models import User
from apps.accounts.services import passwords, users
from apps.accounts.user_serializers import (
    CompaniesInputSerializer,
    DeactivateInputSerializer,
    ReactivateInputSerializer,
    ResetPasswordInputSerializer,
    UserCreateInputSerializer,
    UserUpdateInputSerializer,
)
from core import bulk
from core.errors import NotFound, ValidationFailed
from core.events import record_event
from core.exporter import (
    CSV,
    XLSX,
    ExportColumn,
    build_csv,
    build_xlsx,
    export_filename,
    safe_filters,
)
from core.filters import apply_filters
from core.pagination import paginate
from core.permissions.drf import require_global_permission
from core.ratelimit import throttle
from core.views import GlobalAPIView

MANAGE = require_global_permission("users.manage")


class UsersAdminView(GlobalAPIView):
    permission_classes = [IsAuthenticated, MANAGE]


def _user_or_404(pk) -> User:
    user = user_queries.get_user(pk)
    if user is None:
        raise NotFound("We could not find that user.")
    return user


def _fresh(pk) -> dict:
    return user_queries.user_payload(_user_or_404(pk))


class UserListView(UsersAdminView):
    # POST carries the initial password, so it is exempt from idempotency keys: the stored
    # request fingerprint would be a hash of the password (AS-116). Duplicate submits are stopped
    # by the unique email and employee ID instead.
    idempotent = False

    def get(self, request):
        qs = apply_filters(
            user_queries.users_queryset(), request.query_params, user_queries.FILTER_SPEC
        )
        return Response(paginate(qs, request.query_params, to_payload=user_queries.user_payload))

    def post(self, request):
        data = UserCreateInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        user = users.create_user(
            full_name=v["full_name"],
            email=v["email"],
            employee_id=v["employee_id"],
            initial_password=v["initial_password"],
            is_technical_admin=v["is_technical_admin"],
            companies=[dict(c) for c in v.get("companies") or []],
            actor=request.user,
            request=request,
        )
        return Response(_fresh(user.pk), status=201)


class UserDetailView(UsersAdminView):
    def get(self, request, id):
        return Response(user_queries.user_payload(_user_or_404(id)))

    def patch(self, request, id):
        target = _user_or_404(id)
        data = UserUpdateInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        changes = dict(data.validated_data)
        expected = changes.pop("expected_updated_at", None)
        users.update_user(
            target,
            changes=changes,
            expected_updated_at=expected,
            actor=request.user,
            request=request,
        )
        return Response(_fresh(target.pk))


class UserCompaniesView(UsersAdminView):
    def put(self, request, id):
        target = _user_or_404(id)
        data = CompaniesInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        users.set_companies(
            target,
            [dict(c) for c in data.validated_data["companies"]],
            actor=request.user,
            request=request,
        )
        return Response(_fresh(target.pk))


class UserDeactivateView(UsersAdminView):
    def post(self, request, id):
        target = _user_or_404(id)
        data = DeactivateInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        users.deactivate_user(
            target,
            reason=data.validated_data["reason"].strip(),
            actor=request.user,
            request=request,
            expected_updated_at=data.validated_data.get("expected_updated_at"),
        )
        return Response(_fresh(target.pk))


class UserReactivateView(UsersAdminView):
    def post(self, request, id):
        target = _user_or_404(id)
        data = ReactivateInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        users.reactivate_user(
            target,
            actor=request.user,
            request=request,
            expected_updated_at=data.validated_data.get("expected_updated_at"),
        )
        return Response(_fresh(target.pk))


class UserResetPasswordView(UsersAdminView):
    """The administrator types a temporary password; the person must change it at next sign-in.
    The answer is empty: no secret ever travels back. Exempt from idempotency keys so the stored
    request fingerprint never hashes the password (AS-116)."""

    idempotent = False

    def post(self, request, id):
        target = _user_or_404(id)
        data = ResetPasswordInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        passwords.admin_reset_password(
            target,
            data.validated_data["temporary_password"],
            actor=request.user,
            request=request,
        )
        return Response(status=204)


# --- export ---

EXPORT_COLUMNS = [
    ExportColumn("fullName", "Name"),
    ExportColumn("email", "Email"),
    ExportColumn("employeeId", "Employee ID"),
    ExportColumn("companies", "Companies and roles"),
    ExportColumn("defaultCompany", "Default company"),
    ExportColumn("status", "Status"),
    ExportColumn("lastLoginAt", "Last sign-in", "datetime"),
    ExportColumn("createdAt", "Created", "datetime"),
]
MAX_EXPORT_ROWS = 5000


def _export_row(user: User) -> dict:
    payload = user_queries.user_payload(user)
    parts = []
    for company in payload["companies"]:
        roles = ", ".join(r.replace("_", " ") for r in company["roles"])
        parts.append(f"{company['code']}: {roles}")
    if user.is_technical_admin:
        parts.insert(0, "Technical admin")
    return {
        "fullName": user.full_name,
        "email": user.email,
        "employeeId": user.employee_id,
        "companies": "; ".join(parts),
        "defaultCompany": payload["default_company"] or "",
        "status": user.status,
        "lastLoginAt": user.last_login_at,
        "createdAt": user.created_at,
    }


class UserExportView(UsersAdminView):
    throttle_classes = [throttle("export", "20/m")]

    def get(self, request):
        params = request.query_params
        fmt = (params.get("format") or "xlsx").lower()
        if fmt not in {"xlsx", "csv"}:
            raise ValidationFailed(
                "Choose xlsx or csv.", field_errors={"format": ["Use xlsx or csv."]}
            )
        wanted = [c.strip() for c in (params.get("columns") or "").split(",") if c.strip()]
        by_key = {c.key: c for c in EXPORT_COLUMNS}
        if any(k not in by_key for k in wanted):
            raise ValidationFailed("Unknown column.", field_errors={"columns": ["Unknown column."]})
        columns = [by_key[k] for k in wanted] or list(EXPORT_COLUMNS)
        qs = apply_filters(user_queries.users_queryset(), params, user_queries.FILTER_SPEC)
        rows = [_export_row(u) for u in qs[: MAX_EXPORT_ROWS + 1]]
        if len(rows) > MAX_EXPORT_ROWS:
            raise ValidationFailed("That is more than 5,000 users. Narrow the filters.")
        record_event(
            event_type="export.downloaded",
            actor=request.user,
            request=request,
            payload={
                "screen": "Users",
                "filters": safe_filters(params),
                "row_count": len(rows),
                "format": fmt,
            },
        )
        data = build_xlsx(rows, columns, "Users") if fmt == "xlsx" else build_csv(rows, columns)
        response = HttpResponse(data, content_type=XLSX if fmt == "xlsx" else CSV)
        name = export_filename("Users", "ALL", fmt)
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


# --- bulk ---


@dataclasses.dataclass(frozen=True)
class AdminContext:
    """What ``run_bulk`` needs from a context, for a global (company-less) action."""

    user: User
    reason: str
    request: object = None  # so each row's event carries the caller's IP and browser
    company: None = None
    source: str = "api"


def can_manage_users(item, ctx: AdminContext) -> bool:
    return bool(ctx.user.is_active and ctx.user.is_technical_admin)


def deactivate_row(user_id, ctx: AdminContext) -> None:
    users.deactivate_user(
        User.objects.get(pk=user_id), reason=ctx.reason, actor=ctx.user, request=ctx.request
    )


class BulkDeactivateView(UsersAdminView):
    def post(self, request):
        data = DeactivateInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        selection = bulk.resolve_selection(
            request.data,
            queryset=User.objects.all(),
            spec=user_queries.FILTER_SPEC,
        )
        if len(selection) > bulk.ASYNC_THRESHOLD:
            raise ValidationFailed(f"Select at most {bulk.ASYNC_THRESHOLD} users at a time.")
        ctx = AdminContext(
            user=request.user, reason=data.validated_data["reason"].strip(), request=request
        )
        result = bulk.run_bulk(
            selection,
            deactivate_row,
            ctx,
            "accounts.user.bulk_deactivated",
            row_permission=can_manage_users,
            request=request,
            extra={"reason": ctx.reason},
        )
        return Response(result)
