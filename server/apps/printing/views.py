"""Print data for the browser print routes (U26 C2, AS-18). Staff only; there are no public routes.

GET applications/<id>/print-sheet            JSON of one A4 interview sheet
GET interview-batches/<id>/print-sheets      the day's sheets in slot order
GET interview-batches/<id>/resumes.pdf       the day's resumes merged in slot order, footer stamped

All need ``applications.print`` on the job (panel members hold it on their own job). Every call is
logged (``printing.sheet.printed`` / ``document.printed``).
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.printing import services
from core.formatting import fmt_date
from core.ratelimit import throttle
from core.views import CompanyAPIView


class _PanelCapable(CompanyAPIView):
    """``applications.print`` is a panel key: the object-level lookup decides (404 / 403)."""

    def get_permissions(self):
        return [IsAuthenticated()]


class ApplicationPrintSheetView(_PanelCapable):
    def get(self, request, company, id):
        return Response(services.single_sheet(request.ctx, id, request=request))


class BatchPrintSheetsView(_PanelCapable):
    def get(self, request, company, id):
        return Response(services.batch_sheets(request.ctx, id, request=request))


class BatchResumesPdfView(_PanelCapable):
    # a merge is heavy: a few a minute per user is plenty for a hiring day
    throttle_classes = [throttle("resumes-pdf", "6/m")]

    def get(self, request, company, id):
        pdf, counts, batch = services.merged_resumes(request.ctx, id, request=request)
        response = HttpResponse(pdf, content_type="application/pdf")
        name = f"Resumes_{fmt_date(batch.date)}.pdf"
        response["Content-Disposition"] = f'inline; filename="{name}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cache-Control"] = "private, no-store"
        response["Content-Length"] = str(len(pdf))
        response["X-Resumes-Merged"] = str(counts["merged"])
        response["X-Resumes-Skipped"] = str(counts["skipped"])
        # application numbers of the skipped candidates (not personal data)
        response["X-Resumes-Skipped-Numbers"] = ",".join(counts["skipped_numbers"])
        return response
