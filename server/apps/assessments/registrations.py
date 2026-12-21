"""Hooks of the assessments app into the core registries (imported by ``AssessmentsConfig.ready``).

* ``document_access`` for ``assessment.paper`` and ``assessment.answer_key``;
* ``file_rules``: PDF only, 10 MB;
* ``job_readiness``: ``MAX_MARKS_MISSING`` until the job has a test set with max marks. A rehire job
  (v1.6) needs no test set (AS-284);
* ``job_clone_hooks``: a cloned job starts with a copy of the test set;
* ``applicant_summary_fields``: ``assessment`` = the latest score for team views (U26).
"""

from __future__ import annotations

from apps.assessments import services
from apps.assessments.models import AssessmentFile
from apps.assessments.selectors import current_assessment, summary_provider
from apps.jobs.scoping import job_permissions
from apps.jobs.services.rehire_defaults import is_rehire
from core import registries

PAPER_KEY = "assessments.view"
ANSWER_KEY = "assessments.answer_key.view"


def _document_access(ctx, document, action: str) -> bool:
    """Who may open a test-set file: whoever holds the key on the job the file belongs to.

    Papers need ``assessments.view`` on that job (HR admin, recruiter, hiring manager in scope,
    panel members of that job). The answer key needs ``assessments.answer_key.view`` (HR admin and
    the hiring manager); recruiters and panel members never get it. Viewing, downloading and
    printing are all allowed under the same key and all of them are logged by core.

    Printing a *paper* is narrower (plan "Print test papers": hiring manager and panel only): it
    also needs ``assessments.score`` on the job (HR admin, hiring manager) or a seat on the job's
    panel, so a recruiter can read a paper but not print it (U26).
    """
    if (
        ctx is None
        or getattr(ctx, "company", None) is None
        or document.company_id != ctx.company.pk
    ):
        return False
    if action not in ("view", "download", "print"):
        return False
    need = ANSWER_KEY if document.owner_type.startswith(services.KEY_OWNER) else PAPER_KEY
    files = AssessmentFile.objects.filter(document_id=document.pk).select_related(
        "assessment__job_post"
    )
    for item in files:
        job = item.assessment.job_post
        if job.company_id != ctx.company.pk or need not in (keys := job_permissions(ctx, job)):
            continue
        if action == "print" and need == PAPER_KEY:
            on_panel = ctx.user is not None and job.panel.filter(pk=ctx.user.pk).exists()
            if "assessments.score" not in keys and not on_panel:
                continue
        return True
    return False


def _max_marks_ready(job) -> list[str]:
    current = current_assessment(job)
    if current is None and is_rehire(job.requisition):
        return []  # user decision 15-12-2026: rehire jobs skip the test (AS-284)
    return [] if current is not None and current.max_marks else ["MAX_MARKS_MISSING"]


def _clone(*, source_job, new_job, ctx) -> None:
    services.clone_test_set(source_job=source_job, new_job=new_job, ctx=ctx)


registries.document_access.register(services.PAPER_OWNER, _document_access)
registries.document_access.register(services.KEY_OWNER, _document_access)
registries.file_rules.register(
    "assessment.",
    registries.FileRules(allowed=frozenset({"pdf"}), max_bytes=services.FILE_MAX_BYTES),
)
registries.job_readiness.register("assessments", _max_marks_ready)
registries.job_clone_hooks.register("assessments", _clone)
registries.applicant_summary_fields.register("assessment", summary_provider)
