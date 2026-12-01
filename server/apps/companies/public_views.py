"""Public company endpoints (no authentication): only the logo image."""

from __future__ import annotations

from django.http import HttpResponse

from apps.companies.models import Company
from core import storage
from core.errors import NotFound
from core.views import PublicAPIView

LOGO_CACHE_SECONDS = 3600


class PublicLogoView(PublicAPIView):
    """``GET /api/v1/public/companies/<slug>/logo``: the image and nothing else (cache 1 h)."""

    def perform_content_negotiation(self, request, force=False):
        renderer = self.get_renderers()[0]  # an <img> may send Accept: image/png only
        return renderer, renderer.media_type

    def get(self, request, slug):
        company = Company.objects.select_related("logo").filter(slug=slug, status="active").first()
        if company is None or company.logo is None or company.logo.status != "active":
            raise NotFound("This company has no logo.")
        document = company.logo
        etag = f'"{document.sha256_id}"'
        if request.headers.get("If-None-Match") == etag:
            response = HttpResponse(status=304)
        else:
            response = HttpResponse(
                storage.read_bytes(document), content_type=document.content_type
            )
        response["ETag"] = etag
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cross-Origin-Resource-Policy"] = "cross-origin"
        self.headers["Cache-Control"] = f"public, max-age={LOGO_CACHE_SECONDS}"
        return response
