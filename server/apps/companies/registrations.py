"""Hooks into core registries (CONTRACTS 4.23, 4.16). Imported by ``CompaniesConfig.ready``."""

from __future__ import annotations

from core import registries


def _logo_access(ctx, document, action: str) -> bool:
    """Staff may view their company's logo; saving or printing it needs ``companies.manage``.
    Anonymous readers use the public logo endpoint only (never a file URL)."""
    if ctx is None or getattr(ctx, "company", None) is None:
        return False
    if document.company_id != ctx.company.pk:
        return False
    return action == "view" or ctx.has("companies.manage")


registries.document_access.register("company.logo", _logo_access)
registries.file_rules.register(
    "company.logo", registries.FileRules(allowed=frozenset({"png", "jpg"}), max_bytes=1024 * 1024)
)
