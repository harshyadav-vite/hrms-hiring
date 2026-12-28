"""Read side of the pipeline: applicant list, detail, answers, board (U16).

Everything starts from ``visible_applications`` (CONTRACTS 5.3): HR admin, recruiter and
technical admin see the company, a hiring manager their departments and named jobs, a panel member
only applications with a live interview on a job they sit on. Another company's rows never appear.

**Masking happens here, never in the client** (C12, AS-09):

* contact (email, phone) is masked unless the viewer holds ``applications.contact.view`` *on that
  job* (``job_permissions``: a role key never leaks onto a job seen only through the panel);
* compensation answers (``Answer.sensitive``) are never in any payload; only the unmask service
  decrypts them.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import structlog
from django.db.models import Count, Q, QuerySet
from django.db.models.functions import Lower

from apps.applications.models import (
    CLOSED_STAGES,
    CUSTOM_PREFIX,
    Answer,
    Application,
    ApplicationTag,
    StageMove,
    Tag,
)
from apps.applications.scoping import get_application_for, visible_applications
from apps.jobs.scoping import job_permissions
from core import registries
from core.errors import Forbidden, NotFound
from core.filters import (
    BoolFilter,
    DateRangeFilter,
    EnumFilter,
    Filter,
    FilterSpec,
    RelationFilter,
    _bad,
    _split,
)
from core.masking import mask_email, mask_phone

log = structlog.get_logger("hrms.applications")

CONTACT_KEY = "applications.contact.view"
COMPENSATION_KEY = "applications.compensation.view"

STAGE_LABELS: dict[str, str] = {
    "applied": "Applied",
    "screening": "Screening",
    "shortlisted": "Shortlisted",
    "interview": "Interview",
    "documents": "Documents",
    "offer": "Offer",
    "hired": "Hired",
    "rejected": "Rejected",
    "withdrawn": "Withdrawn",
    "offer_declined": "Offer declined",
}
# Stages a person can put an application into by hand or by dragging a card (H02).
MANUAL_STAGES = ("applied", "screening", "shortlisted")
LATER_STAGES = ("interview", "documents", "offer", "hired")
CLOSED_BOARD_STAGES = ("rejected", "withdrawn", "offer_declined")


# --- who may see what -----------------------------------------------------------------------


class Viewer:
    """The signed-in user for the length of one request: keys per job are worked out once."""

    def __init__(self, ctx, *, mask_contact: bool = False) -> None:
        self.ctx = ctx
        # Action responses (move, reject, restore) never carry unmasked contact: opening the
        # detail is what logs a contact view, so a response that did not log one stays masked.
        self.mask_contact = mask_contact
        self._keys: dict = {}
        self._stage_names: dict[str, str] | None = None

    def keys(self, job) -> frozenset[str]:
        if job.pk not in self._keys:
            self._keys[job.pk] = job_permissions(self.ctx, job)
        return self._keys[job.pk]

    def can(self, job, key: str) -> bool:
        if key == CONTACT_KEY and self.mask_contact:
            return False
        return key in self.keys(job)

    def stage_label(self, stage: str) -> str:
        if stage in STAGE_LABELS:
            return STAGE_LABELS[stage]
        if stage.startswith(CUSTOM_PREFIX):
            if self._stage_names is None:
                from apps.stages.models import PipelineStage

                self._stage_names = {
                    f"{CUSTOM_PREFIX}{pk}": name
                    for pk, name in PipelineStage.objects.filter(
                        company_id=self.ctx.company.pk
                    ).values_list("pk", "name")
                }
            return self._stage_names.get(stage, "Custom stage")
        return stage.replace("_", " ").capitalize()


def readable_applications(ctx) -> QuerySet[Application]:
    """Applications the user may open: staff scope with ``applications.read`` plus, on jobs they sit
    on the panel of, those with a live interview (``applications.read_panel``)."""
    return visible_applications(ctx, need="applications.read") | visible_applications(
        ctx, need="applications.read_panel"
    )


def get_readable(ctx, application_id) -> Application:
    """One application the user may open (staff read, or panel read on a job they sit on)."""
    try:
        return get_application_for(ctx, application_id, need="applications.read")
    except (Forbidden, NotFound):
        return get_application_for(ctx, application_id, need="applications.read_panel")


def with_related(qs: QuerySet[Application]) -> QuerySet[Application]:
    return qs.select_related(
        "job_post", "job_post__department", "candidate", "rejection_reason"
    ).prefetch_related("application_tags__tag")


# --- filters ---------------------------------------------------------------------------------


@dataclasses.dataclass
class KnockoutFilter(Filter):
    """``?knockout=true`` keeps flagged applications, ``false`` the unflagged ones (F11)."""

    def apply(self, qs, name, params):
        raw = (params.get(name) or "").strip().lower()
        if not raw:
            return qs
        if raw not in {"true", "false"}:
            raise _bad(name, "Use true or false.")
        flagged = ~Q(knockout_flags=[])
        return qs.filter(flagged) if raw == "true" else qs.exclude(flagged)


@dataclasses.dataclass
class TagsFilter(Filter):
    """``?tags=<id>,<id>``: applications carrying any of these tags."""

    def apply(self, qs, name, params):
        raw = params.get(name)
        if not raw:
            return qs
        wanted = _uuids(name, raw)
        return qs.filter(
            pk__in=ApplicationTag.objects.filter(tag_id__in=wanted).values("application_id")
        )


def _uuids(name: str, raw: str):
    import uuid

    out = []
    for part in _split(raw):
        try:
            out.append(uuid.UUID(part))
        except ValueError:
            raise _bad(name, "Pick values from the list.") from None
    return out


# Wire names equal the grid's column keys and the export's column keys.
SORT = {
    "number": "number",
    "candidateName": "candidate__full_name",
    "job": "job_post__title",
    "department": "job_post__department__name",
    "stage": "stage",
    "applied": "submitted_at",
}


def filter_spec_for(ctx) -> FilterSpec:
    """The grid's filters. The search also matches the stored email, but only for holders of
    ``applications.contact.view`` (anyone else could read masked emails back by guessing)."""
    search = ["number", "candidate__full_name"]
    if ctx.has(CONTACT_KEY):
        search.append("candidate__email")
    return FilterSpec(
        fields={
            "job": RelationFilter("job_post_id"),
            "stage": EnumFilter("stage"),
            "department": RelationFilter("job_post__department_id"),
            "applied": DateRangeFilter("submitted_at"),
            "knockout": KnockoutFilter("knockout_flags"),
            "tags": TagsFilter("pk"),
            "open": BoolFilter("is_open"),
        },
        search=search,
        sort=SORT,
        default_sort="-applied,number",
    )


# --- payloads --------------------------------------------------------------------------------


def _iso(value: dt.datetime | None) -> str | None:
    return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z") if value else None


def contact_for(application: Application, viewer: Viewer) -> dict:
    """Email and phone as this viewer may see them."""
    unmasked = viewer.can(application.job_post, CONTACT_KEY)
    candidate = application.candidate
    return {
        "email": candidate.email if unmasked else mask_email(candidate.email),
        "phone": (candidate.phone if unmasked else mask_phone(candidate.phone))
        if candidate.phone
        else "",
        "contact_masked": not unmasked,
    }


def row_payload(application: Application, viewer: Viewer) -> dict:
    """``ApplicationRow`` (grid, kanban card, export source). No notes, no compensation."""
    job = application.job_post
    keys = viewer.keys(job)
    reason = application.rejection_reason
    return {
        "id": str(application.pk),
        "number": application.number,
        "candidate_name": application.candidate.full_name,
        **contact_for(application, viewer),
        "job_id": str(job.pk),
        "job_title": job.title,
        "department_id": str(job.department_id),
        "department_name": job.department.name,
        "stage": application.stage,
        "stage_label": viewer.stage_label(application.stage),
        "is_open": application.is_open,
        "applied_at": _iso(application.submitted_at),
        "knockout_flags": list(application.knockout_flags or []),
        "tags": sorted(
            (
                {
                    "id": str(at.tag_id),
                    "name": at.tag.name,
                    "active": at.tag.status == Tag.STATUS_ACTIVE,
                }
                for at in application.application_tags.all()
            ),
            key=lambda t: t["name"].lower(),
        ),
        "rejection_reason": {"id": str(reason.pk), "label": reason.label} if reason else None,
        "can": {
            "move": "applications.move" in keys,
            "reject": "applications.reject" in keys,
            "restore": "applications.restore" in keys,
            "notes": "applications.notes" in keys,
            "tags": "applications.tags" in keys,
            "compensation": COMPENSATION_KEY in keys,
        },
        "updated_at": _iso(application.updated_at),
    }


def _resume_of(application: Application) -> dict | None:
    row = (
        Answer.objects.filter(application=application, question_id="qresume", sensitive=False)
        .values_list("value", flat=True)
        .first()
    )
    if isinstance(row, list) and row and isinstance(row[0], dict) and row[0].get("documentId"):
        first = row[0]
        return {
            "document_id": str(first["documentId"]),
            "filename": first.get("filename", ""),
            "size_bytes": first.get("sizeBytes"),
        }
    return None


def _rejection_note(application: Application) -> dict | None:
    if application.stage != "rejected":
        return None
    move = (
        StageMove.objects.filter(application=application, to_stage="rejected")
        .select_related("actor")
        .order_by("-created_at")
        .first()
    )
    reason = application.rejection_reason
    return {
        "reason": reason.label if reason else "",
        "comment": move.reason if move else "",
        "at": _iso(move.created_at) if move else None,
        "by": move.actor.full_name if move and move.actor else "",
    }


def compose_summary(application: Application, ctx) -> dict:
    """Merge every provider's dict under ``summary.<name>`` (CONTRACTS 4.23). A provider that
    fails is skipped and logged: one broken tab must not take the whole applicant down."""
    summary: dict = {}
    for name, fn in registries.applicant_summary_fields.items():
        try:
            summary[name] = fn(application, ctx)
        except Exception:  # noqa: BLE001
            log.error("applications.summary_provider_failed", provider=name, exc_info=True)
    return summary


def _blacklisted_flag(application: Application, viewer: Viewer) -> bool | None:
    """Is this candidate blacklisted (any company, K01)? Only for viewers who may manage the
    blacklist on this job; ``None`` (unknown) for everyone else, so it reveals nothing to them.
    The drawer's "Blacklist this email/phone" action reads it instead of a client-side cache."""
    if not viewer.can(application.job_post, "blacklist.manage"):
        return None
    from apps.blacklist.selectors import is_blocked

    candidate = application.candidate
    return is_blocked(email=candidate.email, phone=candidate.phone)


def detail_payload(application: Application, viewer: Viewer) -> dict:
    """``ApplicationDetail`` = the row plus the things the drawer shows."""
    from apps.applications.kernel import candidate_label

    has_sensitive = Answer.objects.filter(application=application, sensitive=True).exists()
    previous = application.stage_before_rejection
    return {
        **row_payload(application, viewer),
        "candidate_id": str(application.candidate_id),
        "job_state": application.job_post.state,
        "submitted_at": _iso(application.submitted_at),
        "declaration_at": _iso(application.declaration_at),
        "candidate_status": candidate_label(application.stage),
        "stage_before_rejection": previous,
        "stage_before_rejection_label": viewer.stage_label(previous) if previous else "",
        "rejection": _rejection_note(application),
        "resume": _resume_of(application),
        "has_compensation_answers": has_sensitive,
        "blacklisted": _blacklisted_flag(application, viewer),
        "summary": compose_summary(application, viewer.ctx),
        "created_at": _iso(application.created_at),
    }


def _mask_answer(question: dict | None, value, *, show_contact: bool):
    if show_contact or question is None or not isinstance(value, str) or not value:
        return value
    system = question.get("system")
    fmt = (question.get("validation") or {}).get("format")
    if system == "phone":
        return mask_phone(value)
    if system == "email" or fmt == "email":
        return mask_email(value)
    return value


def answers_payload(application: Application, viewer: Viewer) -> dict:
    """The submitted form: schema + non-sensitive answers (contact answers masked per viewer).
    Compensation answers are **not** here: their question ids are listed so the form can show
    "Hidden", and the unmask endpoint is the only way to read them (C12)."""
    schema = application.form_version.schema
    questions = {
        q["id"]: q for section in schema.get("sections", []) for q in section.get("items", [])
    }
    show_contact = viewer.can(application.job_post, CONTACT_KEY)
    answers: dict = {}
    sensitive_ids: list[str] = []
    for row in Answer.objects.filter(application=application).order_by("question_id"):
        if row.sensitive:
            sensitive_ids.append(row.question_id)
            continue
        value = row.get_value(can_view_sensitive=False)
        answers[row.question_id] = _mask_answer(
            questions.get(row.question_id), value, show_contact=show_contact
        )
    return {
        "form_version_id": str(application.form_version_id),
        "schema": schema,
        "answers": answers,
        "sensitive_question_ids": sensitive_ids,
        "can_unmask": viewer.can(application.job_post, COMPENSATION_KEY),
    }


def tag_options(
    ctx, *, search: str = "", limit: int = 25, include_switched_off: bool = False
) -> list[dict]:
    """Tags for pickers. Suggestions (the tag input, the merge target) are active tags only. The
    Applicants filter also lists switched-off tags (labelled) so applicants who still carry one can
    be found; merged tags are never listed (their applicants moved to the target)."""
    qs = Tag.objects.filter(company_id=ctx.company.pk, merged_into__isnull=True)
    if not include_switched_off:
        qs = qs.filter(status=Tag.STATUS_ACTIVE)
    if search.strip():
        qs = qs.filter(name__icontains=search.strip()[:60])
    rows = qs.annotate(uses=Count("application_tags")).order_by("name")[:limit]
    return [
        {
            "id": str(t.pk),
            "name": t.name,
            "label": t.name if t.status == Tag.STATUS_ACTIVE else f"{t.name} (switched off)",
            "uses": t.uses,
            "active": t.status == Tag.STATUS_ACTIVE,
        }
        for t in rows
    ]


TAG_ADMIN_SPEC = FilterSpec(
    fields={"status": EnumFilter("status", choices=("active", "inactive"))},
    search=["name"],
    sort={"name": "name_lower", "uses": "uses", "status": "status", "createdAt": "created_at"},
    default_sort="name",
)


def tag_admin_queryset(ctx):
    """Every tag of the company with its number of uses (the admin grid)."""
    return (
        Tag.objects.filter(company_id=ctx.company.pk)
        .select_related("merged_into")
        .annotate(uses=Count("application_tags"), name_lower=Lower("name"))
    )


def tag_admin_payload(tag: Tag, uses: int | None = None) -> dict:
    merged = tag.merged_into
    return {
        "id": str(tag.pk),
        "name": tag.name,
        "uses": uses if uses is not None else tag.application_tags.count(),
        "status": tag.status,
        "merged_into": {"id": str(merged.pk), "name": merged.name} if merged else None,
        "deactivated_at": tag.deactivated_at,
        "deactivation_reason": tag.deactivation_reason,
        "created_at": tag.created_at,
        "updated_at": tag.updated_at,
    }


def job_options(ctx, *, search: str = "", limit: int = 25) -> list[dict]:
    """Jobs the user may see applicants of (grid and board filters)."""
    job_ids = readable_applications(ctx).values("job_post_id")
    from apps.jobs.models import JobPost

    qs = JobPost.objects.filter(company_id=ctx.company.pk, pk__in=job_ids)
    if search.strip():
        qs = qs.filter(title__icontains=search.strip()[:100])
    return [
        {"id": str(j.pk), "title": j.title, "state": j.state} for j in qs.order_by("title")[:limit]
    ]


def stage_options(ctx) -> list[dict]:
    from apps.stages.models import PipelineStage

    out = [{"value": k, "label": v} for k, v in STAGE_LABELS.items()]
    customs = PipelineStage.objects.filter(company_id=ctx.company.pk, active=True)
    insert_at = 3
    for stage in customs.order_by("position", "name"):
        out.insert(insert_at, {"value": f"{CUSTOM_PREFIX}{stage.pk}", "label": stage.name})
        insert_at += 1
    return out


# --- the kanban board ------------------------------------------------------------------------

BOARD_CARD_LIMIT = 100


def stage_counts(base: QuerySet[Application]) -> dict[str, int]:
    """Applications per stage key in one grouped query. ``base`` must already be scoped through
    ``readable_applications`` (and filtered to one job): the board, the pipeline columns and the
    job page's stage tabs all count through here, so the numbers cannot drift apart."""
    return dict(base.order_by().values("stage").annotate(n=Count("pk")).values_list("stage", "n"))


def stage_counts_payload(ctx, job) -> dict:
    """``GET applications/stage-counts/<jobId>``: what the job page's tabs and funnel show.

    ``stages`` are the pipeline columns in order: Applied, Screening, Shortlisted, the custom stages
    of the job's template, Interview, Documents, Offer, Hired. ``closed`` is Rejected, Withdrawn and
    Offer declined. ``open`` equals what ``applications?open=true`` lists (``is_open``: everything
    except Hired and the three closed stages) and ``total`` is every application the viewer may see
    on the job. Counts are scoped like the grid, so a panel member sees only the applications with
    a live interview. Numbers and labels only: nothing about a candidate."""
    from apps.stages.selectors import column_spec

    counts = stage_counts(readable_applications(ctx).filter(job_post=job))
    occupied = {k for k, n in counts.items() if k.startswith(CUSTOM_PREFIX) and n}
    stages = [
        {"key": spec["stage"], "label": spec["label"], "count": counts.get(spec["stage"], 0)}
        for spec in column_spec(job, extra_custom_keys=occupied)
    ]
    closed = [
        {"key": key, "label": STAGE_LABELS[key], "count": counts.get(key, 0)}
        for key in CLOSED_BOARD_STAGES
    ]
    return {
        "job_id": str(job.pk),
        "stages": stages,
        "closed": closed,
        "open": sum(n for key, n in counts.items() if key not in CLOSED_STAGES),
        "total": sum(counts.values()),
    }


def board_payload(ctx, job, viewer: Viewer) -> dict:
    """Columns for one job: the movable group from the job's stage template (Applied, Screening,
    Shortlisted and the custom sub-stages in the template's order, H01), then read-only
    interview..hired, plus counts of closed applications (H02). ``post_hire_steps`` are the
    template's steps after Hired (only the "Workman onboarding" stub, U78): shown, never a column a
    card can be in."""
    from apps.stages.selectors import column_spec, post_hire_steps, template_for_job

    base = readable_applications(ctx).filter(job_post=job)
    counts = stage_counts(base)
    occupied = {k for k, n in counts.items() if k.startswith(CUSTOM_PREFIX) and n}
    columns = []
    for spec in column_spec(job, extra_custom_keys=occupied):
        stage = spec["stage"]
        cards = with_related(base.filter(stage=stage)).order_by("-submitted_at", "number")[
            :BOARD_CARD_LIMIT
        ]
        count = counts.get(stage, 0)
        columns.append(
            {
                "stage": stage,
                "label": spec["label"],
                "movable": spec["movable"],
                "count": count,
                "has_more": count > BOARD_CARD_LIMIT,
                "cards": [row_payload(a, viewer) for a in cards],
            }
        )
    return {
        "job": {"id": str(job.pk), "title": job.title, "state": job.state},
        "columns": columns,
        "closed": [
            {"stage": s, "label": STAGE_LABELS[s], "count": counts.get(s, 0)}
            for s in CLOSED_BOARD_STAGES
        ],
        "post_hire_steps": post_hire_steps(template_for_job(job)),
    }


# --- the candidate's applications in every company (G02, AS-04) -----------------------------

OTHER_APPLICATIONS_LIMIT = 50


def other_applications_payload(application: Application, viewer_company_id=None) -> list[dict]:
    """The same candidate's other applications in **all** companies, with only the AS-04 fields:
    company name and slug, job title, application number, the staff stage name and the applied
    date. Never answers, scores, documents, notes, contact details, or an id that would open
    another company's record. The caller has already checked that ``application`` is visible."""
    from apps.stages.models import PipelineStage

    rows = list(
        Application.objects.filter(candidate_id=application.candidate_id)
        .exclude(pk=application.pk)
        .select_related("company", "job_post")
        .order_by("-submitted_at", "number")[:OTHER_APPLICATIONS_LIMIT]
    )
    custom_ids = [r.stage[len(CUSTOM_PREFIX) :] for r in rows if r.stage.startswith(CUSTOM_PREFIX)]
    # The viewer's own company sees its custom stage names; another company's internal stage
    # name is not theirs to read, so a row there shows what the candidate sees (U23 review L1).
    names = {
        f"{CUSTOM_PREFIX}{pk}": (name if company_id == viewer_company_id else cand_label)
        for pk, name, company_id, cand_label in PipelineStage.objects.filter(
            pk__in=_valid_uuids(custom_ids)
        ).values_list("pk", "name", "company_id", "candidate_label")
    }

    def label(stage: str) -> str:
        if stage in STAGE_LABELS:
            return STAGE_LABELS[stage]
        if stage.startswith(CUSTOM_PREFIX):
            return names.get(stage, "Custom stage")
        return stage.replace("_", " ").capitalize()

    return [
        {
            "company_name": r.company.name,
            "company_slug": r.company.slug,
            "job_title": r.job_post.title,
            "number": r.number,
            "stage_label": label(r.stage),
            "applied_at": _iso(r.submitted_at),
        }
        for r in rows
    ]


def _valid_uuids(values: list[str]) -> list:
    import uuid

    out = []
    for value in values:
        try:
            out.append(uuid.UUID(value))
        except ValueError:
            continue
    return out


__all__ = [
    "COMPENSATION_KEY",
    "CONTACT_KEY",
    "MANUAL_STAGES",
    "STAGE_LABELS",
    "Viewer",
    "answers_payload",
    "board_payload",
    "detail_payload",
    "get_readable",
    "other_applications_payload",
    "filter_spec_for",
    "readable_applications",
    "row_payload",
    "with_related",
]
