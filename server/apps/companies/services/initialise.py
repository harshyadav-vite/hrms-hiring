"""Initialise a company: the one routine behind ``seed_companies`` and the New company wizard.

``initialise_company`` runs every initialiser that an app registered in
``core.registries.company_initialisers`` (masters, pipeline stages, email templates, offer
templates, ...), in order, inside one transaction: a company is never left half-initialised. The
companies app knows none of them; a new app adds its defaults by registering one in its
``registrations.py`` and this module never changes.

Rules every initialiser follows:

* signature ``fn(company, *, options, ctx, request=None) -> dict | None``; ``options`` is that
  initialiser's own slice of the wizard options (``{}`` means "fresh defaults");
* idempotent: a second run on the same company creates nothing (rows that already exist are
  skipped, never overwritten, so the HR admin's own edits survive);
* a copy source is another company named by slug; it is looked up with ``source_company`` here,
  which answers an unknown source and a source the caller may not read in the same way;
* it records its own events (what was created, how many).
"""

from __future__ import annotations

import structlog
from django.db import transaction

from apps.accounts.models import CompanyMembership
from apps.companies.models import Company
from core import registries
from core.errors import ValidationFailed
from core.events import record_event

log = structlog.get_logger("hrms.companies")

MODE_NONE = "none"  # an initialiser told to do nothing


def _bad(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(message, field_errors={field: [message]})


def clean_mode(block: dict, field: str, allowed: tuple[str, ...], default: str) -> str:
    """The ``mode`` of an options block: one of ``allowed``, else ``default`` when it is absent."""
    mode = block.get("mode", default)
    if mode not in allowed:
        raise _bad(f"{field}.mode", f"Choose one of: {', '.join(allowed)}.")
    return mode


def source_company(ctx, block: dict, field: str) -> Company:
    """The company named by ``block["source"]`` (a slug) that the caller may copy from.

    The technical admin and system runs may copy from any company; anyone else only from a company
    they are an active member of. An unknown slug and a refused one give the same answer, so the
    wizard cannot be used to find out which companies exist.
    """
    slug = block.get("source")
    problem = _bad(f"{field}.source", "Choose an existing company to copy from.")
    if not isinstance(slug, str) or not slug.strip():
        raise problem
    source = Company.objects.filter(slug=slug.strip().lower()).first()
    if source is None:
        raise problem
    user = getattr(ctx, "user", None)
    if user is not None and not ctx.is_technical_admin:
        member = CompanyMembership.objects.filter(user=user, company=source, status="active")
        if not member.exists():
            raise problem
    return source


def initialise_company(company: Company, *, options: dict | None = None, ctx, request=None) -> dict:
    """Run every registered initialiser for ``company``; returns ``{name: result}``.

    ``options`` maps an initialiser name to its slice of options; an unknown name is a
    programming error (``ValueError``), not user input: the API only forwards keys it defined.
    All-or-nothing: any failure rolls the whole run back.
    """
    options = dict(options or {})
    known = set(registries.company_initialisers.names())
    unknown = sorted(set(options) - known)
    if unknown:
        raise ValueError(f"No company initialiser named {unknown} (registered: {sorted(known)}).")
    results: dict[str, dict] = {}
    with transaction.atomic():
        for name, fn in registries.company_initialisers.ordered():
            block = options.get(name)
            mine = block if isinstance(block, dict) else {}
            results[name] = dict(fn(company, options=mine, ctx=ctx, request=request) or {})
        record_event(
            event_type="companies.company.initialised",
            actor=getattr(ctx, "user", None),
            company=company,
            subject=company,
            request=request,
            source=getattr(ctx, "source", None) if request is None else None,
            payload={"results": results},
        )
    log.info("companies.company.initialised", company=company.slug)
    return results
