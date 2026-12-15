"""Admin area: all companies. Technical admin only (key ``companies.create``).

Global routes (no company in the path), mounted at ``/api/v1/admin/companies``.

Create payload (camelCase on the wire)::

    {
      "name": "Newco Pvt Ltd", "legalName": "...", "slug": "newco", "code": "NEWCO",
      "address": "...", "declarationText": "...",              # optional
      "allowedEmailDomains": ["newco.in"], "allowedOrigins": ["https://newco.in"],
      "branding": {"source": "vdtc", "brandTokens": {"primary": "#112233"}},   # optional
      "masters": [{"kind": "departments", "mode": "copy", "source": "vdtc"},
                  {"kind": "employment-types", "mode": "standard"}],           # optional
      "stages": {"mode": "none" | "copy", "source": "vdtc"},                  # optional
      "emailTemplates": {"mode": "standard" | "copy" | "none", "source": "vdtc"},
      "offerTemplates": {"mode": "standard" | "copy" | "none", "source": "vdtc"},
      "members": [{"userId": "<uuid>", "roles": ["hr_admin"]}]                # optional
    }

Answer 201: the company row (see ``selectors.admin_company_payload``) plus
``initialised`` (per initialiser counts), ``members`` and ``warnings`` (``NO_HR_ADMIN``).
"""

from __future__ import annotations

from rest_framework.response import Response

from apps.companies import selectors
from apps.companies.serializers import CreateCompanyInputSerializer, DeactivateCompanySerializer
from apps.companies.services import create_company as create_svc
from apps.companies.services import lifecycle
from core.errors import ValidationFailed
from core.filters import EnumFilter, FilterSpec, apply_filters
from core.pagination import paginate
from core.permissions.drf import require_global_permission
from core.ratelimit import throttle
from core.views import GlobalAPIView

COMPANY_ADMIN = [require_global_permission("companies.create")]

COMPANY_SPEC = FilterSpec(
    fields={"status": EnumFilter("status", choices=("active", "inactive"))},
    search=["name", "legal_name", "slug", "code"],
    sort={"name": "name", "code": "code", "slug": "slug", "created": "created_at"},
    default_sort="name",
)


class CompanyAdminListView(GlobalAPIView):
    permission_classes = COMPANY_ADMIN

    def get_throttles(self):
        # Creating a tenant is rare; 20 an hour stops a stuck client or a stolen token from
        # filling the table (API4/API6). Reads are not limited here.
        if self.request.method == "POST":
            return [throttle("company-create", "20/h")()]
        return super().get_throttles()

    def get(self, request):
        qs = apply_filters(selectors.admin_company_queryset(), request.query_params, COMPANY_SPEC)
        return Response(
            paginate(qs, request.query_params, to_payload=selectors.admin_company_payload)
        )

    def post(self, request):
        data = CreateCompanyInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        company, extra = create_svc.create_company(
            actor=request.user, data=dict(data.validated_data), request=request
        )
        company = selectors.admin_company_queryset().get(pk=company.pk)
        return Response({**selectors.admin_company_payload(company), **extra}, status=201)


class CompanyCheckView(GlobalAPIView):
    """``GET admin/companies/check?slug=&code=``: live availability for the wizard."""

    permission_classes = COMPANY_ADMIN
    throttle_classes = [throttle("company-check", "120/m")]

    def get(self, request):
        slug = request.query_params.get("slug")
        code = request.query_params.get("code")
        if slug is None and code is None:
            raise ValidationFailed(
                "Send slug, code or both.", field_errors={"slug": ["Send slug, code or both."]}
            )
        if len(slug or "") > 100 or len(code or "") > 40:
            raise ValidationFailed("That value is too long.")
        return Response(create_svc.availability(slug=slug, code=code))


class CompanyDeactivateView(GlobalAPIView):
    """``POST admin/companies/<id>/deactivate`` ``{reason}``: 409 while any job is published."""

    permission_classes = COMPANY_ADMIN

    def post(self, request, id):
        data = DeactivateCompanySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        company = lifecycle.deactivate_company(
            company_id=id, actor=request.user, reason=data.validated_data["reason"], request=request
        )
        company = selectors.admin_company_queryset().get(pk=company.pk)
        return Response(selectors.admin_company_payload(company))


class CompanyReactivateView(GlobalAPIView):
    permission_classes = COMPANY_ADMIN

    def post(self, request, id):
        company = lifecycle.reactivate_company(company_id=id, actor=request.user, request=request)
        company = selectors.admin_company_queryset().get(pk=company.pk)
        return Response(selectors.admin_company_payload(company))
