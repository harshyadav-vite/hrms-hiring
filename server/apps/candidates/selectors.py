"""Read side of the public careers API and small shared helpers (CONTRACTS 6).

Everything that reaches a candidate or an anonymous visitor is built here by ``public_*_payload``
functions that list every field explicitly. Nothing is ever serialised from a model, so a
field added to ``JobPost`` tomorrow cannot leak by accident: it has to be named here first.
Requisition, budget, panel, hiring manager, recruiters, test set, stage template, sender,
review trail and visibility are never read by these functions.
"""

from __future__ import annotations

import re
import uuid

from django.conf import settings
from django.db.models import Exists, F, Func, OuterRef, Q, TextField, Value
from django.db.models.functions import Replace
from django.http import QueryDict
from django.utils import timezone

from apps.accounts.models import CompanyMembership
from apps.candidates.access import issue_form_token
from apps.companies.models import Company
from apps.companies.selectors import logo_url
from apps.forms.option_sources import public_schema
from apps.forms.selectors import published_version
from apps.jobs.models import JobPost
from apps.masters.models import Location
from core.errors import ValidationFailed
from core.filters import (
    MAX_SEARCH_LENGTH,
    MAX_SEARCH_WORDS,
    FilterSpec,
    RelationFilter,
    apply_filters,
)
from core.html_sanitizer import html_to_text, sanitize_job_text
from core.pagination import paginate

NOT_ACCEPTING_MESSAGE = "This job is not accepting applications."
SUMMARY_CHARS = 240
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_FONT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 -]{0,39}$")


def job_accepting(job: JobPost) -> bool:
    """A job takes applications only while it is published, active and before its closing time.
    Paused, closed, in re-review and archived posts do not (F07, CONTRACTS 12.9)."""
    if job.state != JobPost.STATE_PUBLISHED or job.status != "active":
        return False
    return job.closing_at is None or job.closing_at > timezone.now()


# --- which jobs a visitor can reach -------------------------------------------------------------


def reachable_jobs():
    """Job posts a visitor may open by link (any visibility: link_only and internal too).

    Live, paused and closed posts, plus a post sent back for re-review after it had been published
    (it shows as not accepting). Drafts, never-published posts and archived posts do not exist for
    the public (404)."""
    return JobPost.objects.select_related("company", "department", "employment_type").filter(
        Q(state__in=("published", "paused", "closed"))
        | Q(state__in=("in_review", "approved"), published_at__isnull=False),
        status="active",
        company__status="active",
    )


def reachable_job_by_id(job_id) -> JobPost | None:
    return reachable_jobs().filter(pk=job_id).first()


def reachable_job_by_slug(company: Company, slug: str) -> JobPost | None:
    return reachable_jobs().filter(company=company, slug=(slug or "").lower()).first()


def staff_sees_internal(user, company: Company) -> bool:
    """F05: internal jobs are listed only to a signed-in member of this company (or tech admin)."""
    if user is None or not getattr(user, "is_active", False):
        return False
    if user.is_technical_admin:
        return True
    return CompanyMembership.objects.filter(user=user, company=company, status="active").exists()


def listed_jobs(company: Company, *, include_internal: bool):
    """The careers listing: published, active, not past the closing time, visibility public (and
    internal for staff). ``link_only`` is never listed."""
    now = timezone.now()
    visibilities = ["public", "internal"] if include_internal else ["public"]
    return (
        JobPost.objects.select_related("department", "employment_type")
        .prefetch_related("locations")
        .filter(
            company=company,
            state=JobPost.STATE_PUBLISHED,
            status="active",
            visibility__in=visibilities,
        )
        .filter(Q(closing_at__isnull=True) | Q(closing_at__gt=now))
    )


# --- filters ------------------------------------------------------------------------------------

_LIST_SPEC = FilterSpec(
    fields={
        "department": RelationFilter("department_id"),
        "employmentType": RelationFilter("employment_type_id"),
    },
    search=[],  # searched by hand below: it must also look at location names
    sort={"publishedAt": "published_at", "title": "title"},
    default_sort="-published_at",
)


def _location_filter(qs, params: QueryDict):
    raw = params.get("location")
    if not raw:
        return qs
    ids = []
    for part in [p.strip() for p in raw.split(",") if p.strip()][:50]:
        try:
            ids.append(uuid.UUID(part))
        except ValueError:
            raise ValidationFailed(
                "Pick values from the list.",
                field_errors={"location": ["Pick values from the list."]},
            ) from None
    through = JobPost.locations.through
    return qs.filter(Exists(through.objects.filter(jobpost_id=OuterRef("pk"), location_id__in=ids)))


# The entities the sanitiser writes for text (``&amp;`` ``&lt;`` ``&gt;``) and the few an editor or
# a pasted text may carry. ``&amp;`` goes last so ``&amp;lt;`` stays the text "&lt;".
_ENTITIES = (
    ("&nbsp;", " "), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'"),
    ("&#x27;", "'"), ("&amp;", "&"),
)  # fmt: skip


def _plain_text(column: str):
    """What a visitor reads of an HTML column: tags removed and the common entities decoded, so
    "R&D" finds ``R&amp;D`` and "amp" does not find every ampersand. PostgreSQL ``regexp_replace``
    and ``replace`` through the ORM; every pattern is a bound parameter, none is built into SQL."""
    expr = Func(
        F(column), Value("<[^>]*>"), Value(" "), Value("g"),
        function="regexp_replace", output_field=TextField(),
    )  # fmt: skip
    for entity, text in _ENTITIES:
        expr = Replace(expr, Value(entity), Value(text), output_field=TextField())
    return expr


def _search(qs, params: QueryDict):
    words = (params.get("search") or "").strip()[:MAX_SEARCH_LENGTH].split()[:MAX_SEARCH_WORDS]
    through = JobPost.locations.through
    if words:  # the texts are HTML: search what a visitor reads, not tag names like "strong"
        qs = qs.annotate(
            description_text=_plain_text("description"),
            requirements_text=_plain_text("requirements"),
        )
    for word in words:
        qs = qs.filter(
            Q(title__icontains=word)
            | Q(department__name__icontains=word)
            | Q(description_text__icontains=word)
            | Q(requirements_text__icontains=word)
            | Exists(
                through.objects.filter(jobpost_id=OuterRef("pk"), location__name__icontains=word)
            )
        )
    return qs


def list_public_jobs(company: Company, params: QueryDict, *, include_internal: bool) -> dict:
    """The list response: ``results``, cursor fields, ``count`` and the filter ``facets``."""
    base = listed_jobs(company, include_internal=include_internal)
    qs = _search(_location_filter(base, params), params)
    qs = apply_filters(qs, params, _LIST_SPEC)
    page = paginate(qs, params, to_payload=lambda job: public_job_summary_payload(job, company))
    page["facets"] = facets(base)
    return page


def facets(base) -> dict:
    """What the filter menus offer: only values some listed job actually uses."""
    departments: dict = {}
    types: dict = {}
    rows = base.order_by().values_list(
        "department_id", "department__name", "employment_type_id", "employment_type__name"
    )
    for department_id, department_name, type_id, type_name in rows.distinct():
        departments[department_id] = department_name
        if type_id:
            types[type_id] = type_name
    through = JobPost.locations.through
    location_rows = Location.objects.filter(
        Exists(through.objects.filter(location_id=OuterRef("pk"), jobpost_id__in=base.values("pk")))
    ).values_list("id", "name")
    return {
        "departments": _sorted_options(departments.items()),
        "locations": _sorted_options(location_rows),
        "employment_types": _sorted_options(types.items()),
    }


def _sorted_options(pairs) -> list[dict]:
    return [{"id": str(pk), "name": name} for pk, name in sorted(pairs, key=lambda p: p[1].lower())]


# --- payloads -----------------------------------------------------------------------------------


def public_branding(company: Company) -> dict:
    """The few brand values a careers page needs, each checked again here (never the raw JSON)."""
    tokens = company.brand_tokens if isinstance(company.brand_tokens, dict) else {}

    def colour(name):
        value = tokens.get(name)
        return value if isinstance(value, str) and _HEX.match(value) else None

    def font(name):
        value = tokens.get(name)
        return value if isinstance(value, str) and _FONT.match(value) else None

    return {
        "primary": colour("primary"),
        "accent": colour("accent"),
        "heading_font": font("headingFont"),
        "body_font": font("bodyFont"),
        "logo_url": logo_url(company, versioned=True),
    }


def public_company_payload(company: Company) -> dict:
    return {
        "slug": company.slug,
        "name": company.name,
        "branding": public_branding(company),
        "careers_url": f"{settings.PUBLIC_URL.rstrip('/')}/careers/{company.slug}",
    }


def _named(obj) -> dict | None:
    return {"id": str(obj.pk), "name": obj.name} if obj is not None else None


def _experience(job: JobPost) -> dict:
    upper = None
    if job.exp_max_years is not None:
        upper = {"years": job.exp_max_years, "months": job.exp_max_months or 0}
    return {"min": {"years": job.exp_min_years, "months": job.exp_min_months}, "max": upper}


def _salary_range(job: JobPost) -> dict | None:
    """Only when the job says to show it (plan Tab 1); integer rupees per annum (D04)."""
    if not job.show_salary or (job.salary_min is None and job.salary_max is None):
        return None
    return {"min": job.salary_min, "max": job.salary_max, "period": "per_annum"}


def _skills(job: JobPost) -> list[str]:
    raw = job.skills if isinstance(job.skills, list) else []
    return [str(s)[:100] for s in raw if isinstance(s, (str, int))][:50]


def _summary(text: str) -> str:
    """Plain text for a card: the description's visible text on one line, cut to a length."""
    flat = " ".join(html_to_text(text).split())
    return flat if len(flat) <= SUMMARY_CHARS else flat[: SUMMARY_CHARS - 1].rstrip() + "…"


def _job_url(company: Company, job: JobPost, suffix: str = "") -> str:
    return f"{settings.PUBLIC_URL.rstrip('/')}/careers/{company.slug}/jobs/{job.slug}{suffix}"


def public_job_summary_payload(job: JobPost, company: Company) -> dict:
    """A card in the careers list."""
    return {
        "id": str(job.pk),
        "slug": job.slug,
        "title": job.title,
        "department": _named(job.department),
        "locations": [_named(loc) for loc in sorted(job.locations.all(), key=lambda x: x.name)],
        "employment_type": _named(job.employment_type),
        "experience": _experience(job),
        "openings": job.openings,
        "salary_range": _salary_range(job),
        "summary": _summary(job.description),
        "published_at": job.published_at,
        "closing_at": job.closing_at,
        "accepting_applications": job_accepting(job),
        "job_url": _job_url(company, job),
    }


def public_job_payload(job: JobPost) -> dict:
    """The job page. ``form_schema`` / ``form_token`` only while the job takes applications."""
    company = job.company
    accepting = job_accepting(job)
    version = published_version(job) if accepting else None
    payload = public_job_summary_payload(job, company)
    payload.update(
        {
            # Stored HTML is already sanitised; it is cleaned again on the way out so nothing that
            # reached the column by another route can ever reach a visitor as markup.
            "description": sanitize_job_text(job.description),
            "responsibilities": sanitize_job_text(job.responsibilities),
            "requirements": sanitize_job_text(job.requirements),
            "skills": _skills(job),
            "company": public_company_payload(company),
            "apply_url": _job_url(company, job, "/apply"),
            "not_accepting_message": None if accepting else NOT_ACCEPTING_MESSAGE,
            "form_schema": public_schema(version.schema) if version else None,
            "form_version_id": str(version.pk) if version else None,
            "form_token": issue_form_token(job.pk) if accepting else None,
        }
    )
    return payload
