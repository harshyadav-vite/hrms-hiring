"""Hooks of the offers app into the core registries (imported by ``OffersConfig.ready``).

* ``document_access`` for ``offer_template.*``: the template file and its previews are visible to
  whoever manages templates or views offers in that company; letters (U27) register their own;
* ``file_rules``: templates are .docx up to 10 MB, previews are PDF;
* ``job_readiness``: ``OFFER_TEMPLATE_MISSING`` until the job has a usable template;
* ``job_clone_hooks``: a cloned job picks the same template.
"""

from __future__ import annotations

from apps.offers import services
from apps.offers.selectors import job_offer_template
from core import registries


def _template_access(ctx, document, action: str) -> bool:
    if (
        ctx is None
        or getattr(ctx, "company", None) is None
        or document.company_id != ctx.company.pk
    ):
        return False
    if action not in ("view", "download", "print"):
        return False
    return ctx.has("offer_templates.manage") or ctx.has("offers.view")


def _template_ready(job) -> list[str]:
    return [] if job_offer_template(job) is not None else ["OFFER_TEMPLATE_MISSING"]


def _clone(*, source_job, new_job, ctx) -> None:
    services.clone_job_template(source_job=source_job, new_job=new_job, ctx=ctx)


registries.document_access.register("offer_template.", _template_access)
registries.file_rules.register(
    services.TEMPLATE_OWNER,
    registries.FileRules(allowed=frozenset({"docx"}), max_bytes=services.TEMPLATE_MAX_BYTES),
)
registries.file_rules.register(
    services.PREVIEW_OWNER,
    registries.FileRules(allowed=frozenset({"pdf"}), max_bytes=services.PREVIEW_MAX_BYTES),
)
registries.job_readiness.register("offers", _template_ready)
registries.job_clone_hooks.register("offers", _clone)
