"""Route specs for the offer template API (U18 sweeps).

Reading (list, fields, one template, the job's choice) is for ``offers.view`` holders (HR admin,
recruiter, hiring manager); everything that changes or runs a template (upload, check, preview, the
job's choice) needs ``offer_templates.manage`` (HR admin, hiring manager). No route is public: a
test greps every public URL for ``offer-template``.

U27 adds the letter routes. Preview, release, revise and withdraw need ``offers.release`` (hiring
manager); the letter list needs ``offers.view``; the hiring record PDF needs ``hiring_record.view``
(HR admin, technical admin). The four public routes sit under the status token and need a trusted
device. Bodies are empty or minimal so a sweep never starts LibreOffice: a preview without a
designation is a quick 400 and every other call is refused before conversion.

The template factory stores a real .docx whose text fails the filled-letter salary check, so the
sweep's preview calls end with a quick 400 instead of starting LibreOffice for every role.
"""

from __future__ import annotations

from apps.applications.models import Application
from apps.jobs.factories import JobPostFactory
from apps.offers.models import HiringRecord, OfferLetter, OfferTemplate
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


def _application(company) -> Application:
    found = Application.objects.filter(company=company).order_by("created_at").first()
    if found is not None:
        return found
    from apps.applications.factories import ApplicationFactory

    return ApplicationFactory(job_post=JobPostFactory(company=company, state="published"))


def application_kwargs(company) -> dict:
    return {"id": str(_application(company).pk)}


def record_kwargs(company) -> dict:
    """An application with a hiring record, so a read answers 200 for the technical admin."""
    application = _application(company)
    if not HiringRecord.objects.filter(application=application).exists():
        from apps.offers.factories import HiringRecordFactory

        HiringRecordFactory(application=application)
    return {"id": str(application.pk)}


def letter_kwargs(company) -> dict:
    application = _application(company)
    letter = OfferLetter.objects.filter(application=application).first()
    if letter is None:
        from apps.offers.factories import OfferLetterFactory

        letter = OfferLetterFactory(application=application, state="withdrawn")
    return {"id": str(letter.pk)}


def public_token(company) -> dict:
    return {"token": "u27-sweep-token"}


PUBLIC_NOTE = "Status token + trusted device (OTP_REQUIRED otherwise); a wrong token is a 404."
RELEASE = "offers.release"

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
    RouteSpec(
        "offers:letter-preview",
        ("POST",),
        access="permission",
        permission=RELEASE,
        url_kwargs=application_kwargs,
        object_scoped=True,
        body={},
        note="an empty body is a 400 before any conversion",
    ),
    RouteSpec(
        "offers:letter-release",
        ("POST",),
        access="permission",
        permission=RELEASE,
        url_kwargs=application_kwargs,
        object_scoped=True,
        body={"previewId": "00000000-0000-4000-8000-000000000027"},
        note="an unknown preview is a 404 before any conversion",
    ),
    RouteSpec(
        "offers:letters",
        ("GET",),
        access="permission",
        permission="offers.view",
        url_kwargs=application_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "offers:letter-revise",
        ("POST",),
        access="permission",
        permission=RELEASE,
        url_kwargs=letter_kwargs,
        object_scoped=True,
        body={"reason": "u27 probe", "previewId": "00000000-0000-4000-8000-000000000027"},
    ),
    RouteSpec(
        "offers:letter-withdraw",
        ("POST",),
        access="permission",
        permission=RELEASE,
        url_kwargs=letter_kwargs,
        object_scoped=True,
        body={"reason": "u27 probe"},
    ),
    RouteSpec(
        "offers:hiring-record",
        ("GET",),
        access="permission",
        permission="hiring_record.view",
        url_kwargs=record_kwargs,
        object_scoped=True,
        note="HR admin and technical admin only; no record yet is a 404",
    ),
    RouteSpec(
        "offers:public-section",
        ("GET",),
        access="public",
        url_kwargs=public_token,
        note=PUBLIC_NOTE,
    ),
    RouteSpec(
        "offers:public-pdf", ("GET",), access="public", url_kwargs=public_token, note=PUBLIC_NOTE
    ),
    RouteSpec(
        "offers:public-accept",
        ("POST",),
        access="public",
        url_kwargs=public_token,
        note=PUBLIC_NOTE,
    ),
    RouteSpec(
        "offers:public-decline",
        ("POST",),
        access="public",
        url_kwargs=public_token,
        note=PUBLIC_NOTE,
    ),
]
