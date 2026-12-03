"""Route specs for the offer template API (U18 sweeps).

Reading (list, fields, one template, the job's choice) is for ``offers.view`` holders (HR admin,
recruiter, hiring manager); everything that changes or runs a template (upload, check, preview, the
job's choice) needs ``offer_templates.manage`` (HR admin, hiring manager). No route is public: a
test greps every public URL for ``offer-template``.

The template factory stores a real .docx whose text fails the filled-letter salary check, so the
sweep's preview calls end with a quick 400 instead of starting LibreOffice for every role.
"""

from __future__ import annotations

from apps.jobs.factories import JobPostFactory
from apps.offers.models import OfferTemplate
from core import storage
from core.pdf import docx_fields
from core.pdf.tests.helpers import make_docx
from tests.integration.route_spec import RouteSpec

READ = "offers.view"
MANAGE = "offer_templates.manage"


def _template(company) -> OfferTemplate:
    existing = OfferTemplate.objects.filter(company=company, name="Route sweep").first()
    if existing is not None:
        return existing
    data = make_docx(["Dear {{ candidate_name }}", "Gross pay applies."])
    document = storage.put_file(
        data=data,
        filename="sweep.docx",
        allowed={"docx"},
        max_bytes=storage.ZIP_MAX_UNCOMPRESSED,
        owner_type="offer_template.docx",
        company=company,
    )
    return OfferTemplate.objects.create(
        company=company,
        name="Route sweep",
        version=1,
        document=document,
        merge_fields=sorted(docx_fields(data)),
        salary_check_passed=True,
    )


def template_kwargs(company) -> dict:
    return {"id": str(_template(company).pk)}


def job_kwargs(company) -> dict:
    return {"job_id": str(JobPostFactory(company=company, state="draft").pk)}


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec("offers:templates", ("GET",), access="permission", permission=READ),
    RouteSpec("offers:templates", ("POST",), access="permission", permission=MANAGE),
    RouteSpec("offers:template-fields", ("GET",), access="permission", permission=READ),
    RouteSpec(
        "offers:template",
        ("GET",),
        access="permission",
        permission=READ,
        url_kwargs=template_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "offers:template-check",
        ("POST",),
        access="permission",
        permission=MANAGE,
        url_kwargs=template_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "offers:template-preview",
        ("POST",),
        access="permission",
        permission=MANAGE,
        url_kwargs=template_kwargs,
        object_scoped=True,
        note="the sweep template fails the filled-letter salary check: fast 400, no LibreOffice",
    ),
    RouteSpec(
        "offers:job-template",
        ("GET",),
        access="permission",
        permission=READ,
        url_kwargs=job_kwargs,
    ),
    RouteSpec(
        "offers:job-template",
        ("PUT",),
        access="permission",
        permission=MANAGE,
        url_kwargs=job_kwargs,
    ),
]
