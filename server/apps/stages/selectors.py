"""Reads for custom sub-stages and stage templates (H01).

A template is an ordered list of stage keys: ``applied``, ``screening`` and ``shortlisted`` always
in that order, with custom sub-stages (``custom:<id>``) placed anywhere after ``applied``. Only the
custom stages are stored (``StageTemplateItem.position`` = their index in the full list); the core
keys are filled in around them, so the order of the core stages cannot be changed by data alone.

A job uses its own ``stage_template`` or, with none, the company's default template, or, with no
default either, the core stages only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db.models import Count, QuerySet

from apps.stages.models import PipelineStage, StageTemplate
from core.filters import Filter, FilterSpec, _bad, _split

CUSTOM_PREFIX = "custom:"
CORE_ORDER = ("applied", "screening", "shortlisted")
CORE_LABELS = {"applied": "Applied", "screening": "Screening", "shortlisted": "Shortlisted"}
MAX_CUSTOM_PER_TEMPLATE = 30


def stage_key(stage: PipelineStage | uuid.UUID | str) -> str:
    pk = stage.pk if isinstance(stage, PipelineStage) else stage
    return f"{CUSTOM_PREFIX}{pk}"


def parse_custom_key(key: str) -> uuid.UUID | None:
    if not isinstance(key, str) or not key.startswith(CUSTOM_PREFIX):
        return None
    try:
        return uuid.UUID(key[len(CUSTOM_PREFIX) :])
    except ValueError:
        return None


# --- stages ---------------------------------------------------------------------------------


def company_stages(company) -> QuerySet[PipelineStage]:
    return PipelineStage.objects.filter(company=company)


def get_stage(company, stage_id) -> PipelineStage:
    from core.errors import NotFound

    try:
        found = company_stages(company).filter(pk=stage_id).first()
    except (ValueError, TypeError):
        found = None
    if found is None:
        raise NotFound("We could not find that stage.")
    return found


def stage_payload(stage: PipelineStage, *, open_count: int = 0, templates: int = 0) -> dict:
    return {
        "id": str(stage.pk),
        "key": stage_key(stage),
        "name": stage.name,
        "candidate_label": stage.candidate_label,
        "position": stage.position,
        "active": stage.active,
        "open_applications": open_count,
        "templates": templates,
        "created_at": stage.created_at,
        "updated_at": stage.updated_at,
    }


def open_counts(company) -> dict[str, int]:
    """Open applications per custom stage key in one company."""
    from apps.applications.models import Application

    rows = (
        Application.objects.filter(company=company, is_open=True, stage__startswith=CUSTOM_PREFIX)
        .values("stage")
        .annotate(n=Count("pk"))
    )
    return {row["stage"]: row["n"] for row in rows}


@dataclass
class ActiveFilter(Filter):
    """``?active=true`` or ``false``; the grid may send ``true,false`` (= everything)."""

    def apply(self, qs, name, params):
        values = {v.lower() for v in _split(params.get(name) or "")}
        if not values or values == {"true", "false"}:
            return qs
        if not values <= {"true", "false"}:
            raise _bad(name, "Use true or false.")
        return qs.filter(**{self.path: "true" in values})


def stage_filter_spec() -> FilterSpec:
    return FilterSpec(
        fields={"active": ActiveFilter("active")},
        search=["name", "candidate_label"],
        sort={
            "name": "name",
            "candidateLabel": "candidate_label",
            "position": "position",
            "active": "active",
        },
        default_sort="position,name",
    )


def stage_page(ctx, params):
    """One page of the company's custom stages (search, ``?active=``, sort, cursor)."""
    from core.filters import apply_filters
    from core.pagination import paginate

    company = ctx.company
    counts = open_counts(company)
    in_templates = dict(
        company_stages(company).annotate(n=Count("templates")).values_list("pk", "n")
    )
    qs = apply_filters(company_stages(company), params, stage_filter_spec())
    return paginate(
        qs,
        params,
        to_payload=lambda s: stage_payload(
            s, open_count=counts.get(stage_key(s), 0), templates=in_templates.get(s.pk, 0)
        ),
    )


# --- templates ------------------------------------------------------------------------------


def company_templates(company) -> QuerySet[StageTemplate]:
    return StageTemplate.objects.filter(company=company)


def get_template(company, template_id) -> StageTemplate:
    from core.errors import NotFound

    try:
        found = company_templates(company).filter(pk=template_id).first()
    except (ValueError, TypeError):
        found = None
    if found is None:
        raise NotFound("We could not find that stage template.")
    return found


def default_template(company) -> StageTemplate | None:
    return company_templates(company).filter(is_default=True).first()


def entries_of(template: StageTemplate | None) -> list[str]:
    """Every key of the template in order, inactive custom stages included."""
    if template is None:
        return list(CORE_ORDER)
    items = sorted(template.items.all(), key=lambda i: i.position)
    pending = [(i.position, stage_key(i.stage_id)) for i in items]
    out = ["applied"]
    cores = iter(CORE_ORDER[1:])
    idx = 1
    while True:
        if pending and pending[0][0] <= idx:
            out.append(pending.pop(0)[1])
        else:
            nxt = next(cores, None)
            if nxt is None:
                if not pending:
                    break
                out.append(pending.pop(0)[1])
            else:
                out.append(nxt)
        idx += 1
    return out


def template_for_job(job) -> StageTemplate | None:
    """The template this job uses: its own, else the company default, else none."""
    if job.stage_template_id:
        return job.stage_template
    return default_template(job.company)


def active_keys(company, entries: list[str]) -> list[str]:
    """``entries`` without custom stages that are switched off (or gone)."""
    active = {
        stage_key(pk)
        for pk in company_stages(company).filter(active=True).values_list("pk", flat=True)
    }
    return [k for k in entries if not k.startswith(CUSTOM_PREFIX) or k in active]


def job_stage_keys(job) -> list[str]:
    """Pre-interview stage keys of the job's pipeline, in order, active custom stages only."""
    return active_keys(job.company, entries_of(template_for_job(job)))


def custom_keys_allowed(job) -> frozenset[str]:
    return frozenset(k for k in job_stage_keys(job) if k.startswith(CUSTOM_PREFIX))


def template_payload(template: StageTemplate, *, names: dict[str, str] | None = None) -> dict:
    entries = entries_of(template)
    return {
        "id": str(template.pk),
        "name": template.name,
        "is_default": template.is_default,
        "entries": entries,
        "post_hire_steps": post_hire_steps(template),
        "jobs_using": template.job_posts.count(),
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }


def template_filter_spec() -> FilterSpec:
    return FilterSpec(
        fields={},
        search=["name"],
        sort={"name": "name", "isDefault": "is_default", "createdAt": "created_at"},
        default_sort="-isDefault,name",
    )


def template_page(ctx, params):
    from core.filters import apply_filters
    from core.pagination import paginate

    qs = apply_filters(
        company_templates(ctx.company).prefetch_related("items"), params, template_filter_spec()
    )
    return paginate(qs, params, to_payload=template_payload)


def post_hire_steps(template: StageTemplate | None) -> list[dict]:
    """Steps after Hired. Only "Workman onboarding" exists, and it is a stub: no application can be
    moved there and the board shows it as under development."""
    if template is None or not template.workman_onboarding:
        return []
    return [
        {"key": "workman_onboarding", "label": "Workman onboarding", "status": "under_development"}
    ]


# --- columns of the kanban ------------------------------------------------------------------

LATER_COLUMNS = (
    ("interview", "Interview"),
    ("documents", "Documents"),
    ("offer", "Offer"),
    ("hired", "Hired"),
)
CLOSED_COLUMNS = (
    ("rejected", "Rejected"),
    ("withdrawn", "Withdrawn"),
    ("offer_declined", "Offer declined"),
)


def column_spec(job, *, extra_custom_keys: frozenset[str] | set[str] = frozenset()) -> list[dict]:
    """Ordered kanban columns of ``job`` without counts: the movable group from the template (H02),
    then the read-only Interview .. Hired. ``extra_custom_keys`` are custom stages not in the
    template that still hold applications (e.g. after a restore): appended after the template's."""
    names = dict(company_stages(job.company).values_list("pk", "name"))
    labels = dict(company_stages(job.company).values_list("pk", "candidate_label"))
    keys = job_stage_keys(job)
    columns: list[dict] = []

    def custom_column(key: str) -> dict:
        pk = parse_custom_key(key)
        return {
            "stage": key,
            "label": names.get(pk, "Custom stage"),
            "kind": "custom",
            "movable": True,
            "candidate_label": labels.get(pk, "Under review"),
        }

    for key in keys:
        if key.startswith(CUSTOM_PREFIX):
            columns.append(custom_column(key))
        else:
            columns.append(
                {
                    "stage": key,
                    "label": CORE_LABELS[key],
                    "kind": "core",
                    "movable": True,
                    "candidate_label": None,
                }
            )
    for key in sorted(extra_custom_keys - set(keys)):
        columns.append(custom_column(key))
    for key, label in LATER_COLUMNS:
        columns.append(
            {
                "stage": key,
                "label": label,
                "kind": "core",
                "movable": False,
                "candidate_label": None,
            }
        )
    return columns


def pipeline_columns(ctx, job) -> dict:
    """``GET jobs/<id>/pipeline-columns``: the job's ordered columns with the counts the viewer
    may see (same visibility as the board: a panel member counts only applications with a live
    interview). No candidate data."""
    from apps.applications.selectors import readable_applications, stage_counts

    counts = stage_counts(readable_applications(ctx).filter(job_post=job))
    occupied = {k for k, n in counts.items() if k.startswith(CUSTOM_PREFIX) and n}
    template = template_for_job(job)
    columns = [
        {**spec, "count": counts.get(spec["stage"], 0)}
        for spec in column_spec(job, extra_custom_keys=occupied)
    ]
    return {
        "job_id": str(job.pk),
        "template_id": str(template.pk) if template else None,
        "template_name": template.name if template else None,
        "uses_default": not job.stage_template_id,
        "columns": columns,
        "post_hire_steps": post_hire_steps(template),
        "closed": [
            {"stage": key, "label": label, "count": counts.get(key, 0)}
            for key, label in CLOSED_COLUMNS
        ],
    }
