"""Edit tab 1 (job details). Autosave sends only the fields that changed.

Editing the title, description, responsibilities, requirements or salary of an approved,
published or paused post sends it back to review (``require_re_review``); every other change is
logged only (plan "Review and publishing", AS-127)."""

from __future__ import annotations

import datetime as dt

from django.db import transaction

from apps.accounts.models import CompanyMembership
from apps.jobs.kernel import require_re_review
from apps.jobs.models import JobPost
from apps.jobs.selectors import RE_REVIEW_FIELDS, closing_at_for, closing_date_of
from apps.jobs.services.common import lock_job_for_edit
from apps.jobs.services.create_job import (
    MAX_OPENINGS,
    SLUG_RE,
    check_openings,
    lock_requisition,
    needs_named_manager,
    unique_slug,
)
from apps.masters.models import EmploymentType, Location
from core.base_models import diff_changed, snapshot
from core.errors import StateNotAllowed, ValidationFailed
from core.events import record_event
from core.filters import IST
from core.html_sanitizer import (
    JOB_TEXT_POLICY,
    MarkupTooComplex,
    check_markup,
    html_to_text,
    sanitize_job_text,
)

SNAPSHOT_FIELDS = [
    "title", "slug", "requisition", "locations", "employment_type", "exp_min_years",
    "exp_min_months", "exp_max_years", "exp_max_months", "openings", "salary_min", "salary_max",
    "show_salary", "description", "responsibilities", "requirements", "skills", "hiring_manager",
    "recruiters", "closing_at",
]  # fmt: skip

MAX_TEXT = 20_000  # visible characters of a description / responsibilities / requirements
MAX_HTML = 60_000  # stored HTML of the same (markup counts here)
MAX_SKILLS = 30
MAX_SKILL_LEN = 60
MAX_YEARS = 60
MAX_MONEY = 10_000_000_000


def _fail(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(message, field_errors={field: [message]})


def _experience(field: str, value: dict) -> tuple[int, int]:
    years, months = value.get("years"), value.get("months")
    if (
        not isinstance(years, int)
        or not isinstance(months, int)
        or isinstance(years, bool)
        or isinstance(months, bool)
    ):
        raise _fail(field, "Enter years and months as whole numbers.")
    if not 0 <= years <= MAX_YEARS:
        raise _fail(field, f"Years must be between 0 and {MAX_YEARS}.")
    if not 0 <= months <= 11:
        raise _fail(field, "Months must be between 0 and 11.")
    return years, months


def active_people(ctx, ids: list, field: str) -> list:
    """Users who are active members of the session company (anyone else is refused)."""
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return []
    found = set(
        CompanyMembership.objects.filter(
            company=ctx.company, status="active", user__status="active", user_id__in=wanted
        ).values_list("user_id", flat=True)
    )
    if len(found) != len(wanted):
        raise _fail(field, "Choose active people of this company.")
    return wanted


def clean_rich_text(field: str, raw: str | None) -> str:
    """A description, responsibilities or requirements text as it is stored: sanitised HTML (only
    the job-text allow-list survives, see ``core.html_sanitizer``), ``""`` when nothing visible is
    left. Raises ``VALIDATION_ERROR`` when the visible text or the HTML is too long, or when the
    markup is so broken that parsing it is refused (``core.html_sanitizer.check_markup``: input
    over 60 000 characters, or many tags that never close)."""
    try:
        check_markup(raw, JOB_TEXT_POLICY)
    except MarkupTooComplex as exc:
        raise _fail(field, str(exc)) from exc
    clean = sanitize_job_text(raw)
    if len(html_to_text(clean)) > MAX_TEXT:
        raise _fail(field, f"Keep this under {MAX_TEXT:,} characters.")
    if len(clean) > MAX_HTML:
        raise _fail(field, "This text has too much formatting; simplify it.")
    return clean


def _clean_skills(raw: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for item in raw:
        text = " ".join((item or "").split())
        if not text:
            continue
        if len(text) > MAX_SKILL_LEN:
            raise _fail("skills", f"Each skill can be at most {MAX_SKILL_LEN} characters.")
        seen.setdefault(text.lower(), text)
    if len(seen) > MAX_SKILLS:
        raise _fail("skills", f"Add at most {MAX_SKILLS} skills.")
    return list(seen.values())


def update_job(ctx, job_id, changes: dict, *, expected_updated_at=None, request=None):
    """Apply ``changes`` (snake_case keys the serializer allowed) to the job. Returns
    ``(job, sent_back_to_review)``. Errors are listed in ``lock_job_for_edit`` plus
    ``VALIDATION_ERROR`` / ``OPENINGS_EXCEEDED`` / ``STATE_NOT_ALLOWED`` (link and requisition are
    fixed after the draft stage)."""
    with transaction.atomic():
        job = lock_job_for_edit(ctx, job_id, expected_updated_at=expected_updated_at)
        before = snapshot(job, SNAPSHOT_FIELDS)
        draft = job.state == "draft"
        company = ctx.company
        post_save_m2m: dict[str, list] = {}

        if "title" in changes:
            title = (changes["title"] or "").strip()
            if not title or len(title) > 200:
                raise _fail("title", "Enter a title of up to 200 characters.")
            job.title = title

        if "slug" in changes:
            slug = (changes["slug"] or "").strip().lower()
            if slug != job.slug:
                if not draft:
                    raise StateNotAllowed(
                        "The link of a post can only change while it is a draft.",
                        field_errors={"slug": ["The link is fixed once the post leaves draft."]},
                    )
                if not SLUG_RE.fullmatch(slug) or not 3 <= len(slug) <= 100:
                    raise _fail("slug", "Use 3 to 100 lowercase letters, digits and hyphens.")
                if unique_slug(company, slug, exclude_pk=job.pk) != slug:
                    raise ValidationFailed(
                        "This link is already used by another post.",
                        field_errors={"slug": ["This link is already used by another post."]},
                        code="SLUG_TAKEN",
                    )
                job.slug = slug

        requisition_changed = False
        if "requisition_id" in changes and changes["requisition_id"] != job.requisition_id:
            if not draft:
                raise StateNotAllowed(
                    "The requisition can only change while the post is a draft.",
                    field_errors={"requisition_id": ["The requisition is fixed after the draft."]},
                )
            req = lock_requisition(ctx, changes["requisition_id"])
            if req.state != "approved":
                raise StateNotAllowed(
                    "A job post can only be created from an approved requisition.",
                    field_errors={"requisition_id": ["Choose an approved requisition."]},
                )
            job.requisition = req
            job.department = req.department
            if needs_named_manager(ctx, req.department_id):
                job.hiring_manager = ctx.actor  # keep the post visible to its editor (AS-171)
            requisition_changed = True
        if "openings" in changes:
            openings = changes["openings"]
            if not 1 <= openings <= MAX_OPENINGS:
                raise _fail("openings", "Enter 1 or more.")
            if openings < job.hired_count:
                raise _fail("openings", f"{job.hired_count} candidate(s) are already hired.")
            job.openings = openings
        if job.requisition_id and (requisition_changed or "openings" in changes):
            req = (
                job.requisition
                if requisition_changed
                else lock_requisition(ctx, job.requisition_id, require_visible=False)
            )
            check_openings(req, job.openings, exclude_job_id=job.pk)

        if "employment_type_id" in changes:
            et_id = changes["employment_type_id"]
            if et_id is None:
                job.employment_type = None
            else:
                et = EmploymentType.objects.filter(pk=et_id, company=company).first()
                if et is None or (et.status != "active" and et.pk != job.employment_type_id):
                    raise _fail("employment_type_id", "Choose an employment type from the list.")
                job.employment_type = et

        if "location_ids" in changes:
            ids = list(dict.fromkeys(changes["location_ids"]))
            current = set(job.locations.values_list("pk", flat=True))
            found = Location.objects.filter(company=company, pk__in=ids)
            ok = {loc.pk for loc in found if loc.status == "active" or loc.pk in current}
            if len(ok) != len(ids):
                raise _fail("location_ids", "Choose locations from the list.")
            post_save_m2m["locations"] = ids

        if "exp_min" in changes:
            job.exp_min_years, job.exp_min_months = _experience("exp_min", changes["exp_min"])
        if "exp_max" in changes:
            if changes["exp_max"] is None:
                job.exp_max_years = job.exp_max_months = None
            else:
                job.exp_max_years, job.exp_max_months = _experience("exp_max", changes["exp_max"])
        if job.exp_max_years is not None and (
            (job.exp_max_years, job.exp_max_months) < (job.exp_min_years, job.exp_min_months)
        ):
            raise _fail("exp_max", "The maximum experience cannot be less than the minimum.")

        for field in ("salary_min", "salary_max"):
            if field in changes:
                value = changes[field]
                if value is not None and not 0 <= value <= MAX_MONEY:
                    raise _fail(field, "Enter a whole amount in rupees.")
                setattr(job, field, value)
        if (
            job.salary_min is not None
            and job.salary_max is not None
            and job.salary_min > job.salary_max
        ):
            raise _fail("salary_max", "The maximum salary cannot be less than the minimum.")
        if "show_salary" in changes:
            job.show_salary = bool(changes["show_salary"])

        for field in ("description", "responsibilities", "requirements"):
            if field in changes:
                setattr(job, field, clean_rich_text(field, changes[field]))
        if "skills" in changes:
            job.skills = _clean_skills(changes["skills"])

        if "hiring_manager_id" in changes:
            hm = changes["hiring_manager_id"]
            if hm is not None:
                active_people(ctx, [hm], "hiring_manager_id")
            job.hiring_manager_id = hm
        if "recruiter_ids" in changes:
            post_save_m2m["recruiters"] = active_people(
                ctx, changes["recruiter_ids"], "recruiter_ids"
            )

        if "closing_date" in changes:
            day = changes["closing_date"]
            if day is None:
                job.closing_at = None
            elif day != closing_date_of(job):
                today = dt.datetime.now(IST).date()
                if day < today:
                    raise _fail("closing_date", "The closing date cannot be in the past.")
                job.closing_at = closing_at_for(day)

        job.updated_by = ctx.actor
        job.save()
        if "locations" in post_save_m2m:
            job.locations.set(post_save_m2m["locations"])
        if "recruiters" in post_save_m2m:
            job.recruiters.set(post_save_m2m["recruiters"])

        after = snapshot(job, SNAPSHOT_FIELDS)
        change = diff_changed(before, after)
        sent_back = False
        if change["after"]:
            record_event(
                event_type="jobs.job.updated",
                actor=ctx.actor,
                company=ctx.company,
                subject=job,
                payload=change,
                request=request,
                source=ctx.source,
            )
            touched = [f for f in RE_REVIEW_FIELDS if f in change["after"]]
            if touched and job.state in ("approved", "published", "paused"):
                nice = ", ".join(f.replace("_", " ") for f in touched)
                require_re_review(
                    job_id=job.pk,
                    reason=f"Edited after approval: {nice}.",
                    ctx=ctx,
                    request=request,
                )
                sent_back = True
    return JobPost.objects.get(pk=job.pk), sent_back
