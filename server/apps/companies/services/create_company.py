"""Create a company (a new tenant) and everything it needs to start, in one transaction.

Used by ``POST /api/v1/admin/companies`` (technical admin only). Order inside the transaction:

1. check the details (slug and code rules, reserved words, domains, origins) and that the slug and
   the code are free (a friendly 409; the unique constraints decide a race);
2. create the ``Company`` row (active, set-up not complete);
3. branding: the default look, or a copy of another company's tokens and logo, with overrides;
4. ``initialise_company``: masters, stages, email templates, offer templates (registered per app);
5. first people: existing users get a membership with the chosen roles.

Anything that fails rolls the whole thing back, so there is never a half-initialised company.
Mail server passwords and sender addresses are never copied: each company sets its own up on the
existing set-up checklist.
"""

from __future__ import annotations

import structlog
from django.db import IntegrityError, transaction

from apps.accounts.models import CompanyMembership, User, validate_roles
from apps.companies import validators
from apps.companies.models import DEFAULT_DECLARATION_TEXT, Company
from apps.companies.services.initialise import initialise_company, source_company
from apps.companies.services.logo import LOGO_KINDS, LOGO_MAX_BYTES, LOGO_OWNER
from core import storage
from core.base_models import snapshot
from core.errors import Conflict, Forbidden, ValidationFailed
from core.events import record_event
from core.middleware import clear_public_origins_cache
from core.tenancy import build_context

log = structlog.get_logger("hrms.companies")

UNIQUE_VIOLATION = "23505"  # PostgreSQL SQLSTATE
MAX_MEMBERS = 50
CREATED_FIELDS = (
    "name",
    "legal_name",
    "slug",
    "code",
    "address",
    "allowed_email_domains",
    "allowed_origins",
    "brand_tokens",
)


def _text(value, field: str, minimum: int, maximum: int) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if len(text) < minimum:
        raise validators.bad(field, "This field is required.")
    if len(text) > maximum:
        raise validators.bad(field, f"Use at most {maximum} characters.")
    return text


def availability(*, slug: str | None = None, code: str | None = None) -> dict:
    """Is this web address / short code usable for a new company? Only the asked keys are answered.

    ``{"slug": {"value", "valid", "available", "reason"}, "code": {...}}``; ``reason`` is
    ``invalid``, ``reserved`` or ``taken`` when not available (a company of any status counts).
    """
    out: dict[str, dict] = {}
    if slug is not None:
        entry = {"value": (slug or "").strip().lower(), "valid": True, "available": True}
        try:
            entry["value"] = validators.normalize_new_slug(slug)
        except ValidationFailed as exc:
            entry.update(valid=False, available=False, message=exc.field_errors["slug"][0])
            entry["reason"] = "reserved" if "reserved" in entry["message"] else "invalid"
        else:
            if Company.objects.filter(slug=entry["value"]).exists():
                entry.update(
                    available=False,
                    reason="taken",
                    message="Another company already uses this web address.",
                )
        out["slug"] = entry
    if code is not None:
        entry = {"value": (code or "").strip().upper(), "valid": True, "available": True}
        try:
            entry["value"] = validators.normalize_new_code(code)
        except ValidationFailed as exc:
            entry.update(
                valid=False, available=False, reason="invalid", message=exc.field_errors["code"][0]
            )
        else:
            if Company.objects.filter(code=entry["value"]).exists():
                entry.update(
                    available=False,
                    reason="taken",
                    message="Another company already uses this short code.",
                )
        out["code"] = entry
    return out


def _taken(slug: str, code: str) -> Conflict | None:
    errors: dict[str, list[str]] = {}
    if Company.objects.filter(slug=slug).exists():
        errors["slug"] = ["Another company already uses this web address."]
    if Company.objects.filter(code=code).exists():
        errors["code"] = ["Another company already uses this short code."]
    if not errors:
        return None
    return Conflict("A company with these details already exists.", field_errors=errors)


def copy_branding(
    source: Company, company: Company, *, overrides: dict, actor, request=None
) -> Company:
    """Tokens (colours and fonts) and logo of ``source``, then the explicit ``overrides``."""
    tokens = {k: v for k, v in (source.brand_tokens or {}).items() if k in validators.BRAND_KEYS}
    company.brand_tokens = validators.normalize_brand_tokens(company.brand_tokens, tokens)
    logo_copied = False
    if source.logo_id:
        original = source.logo
        company.logo = storage.put_file(
            data=storage.read_bytes(original),
            filename=original.original_filename or "logo.png",
            allowed=set(LOGO_KINDS),
            max_bytes=LOGO_MAX_BYTES,
            owner_type=LOGO_OWNER,
            owner_id=company.pk,
            company=company,
            kind="logo",
            actor=actor,
            request=request,
        )
        logo_copied = True
    if overrides:
        company.brand_tokens = validators.normalize_brand_tokens(company.brand_tokens, overrides)
    company.save()
    record_event(
        event_type="companies.init.branding",
        actor=actor,
        company=company,
        subject=company,
        request=request,
        payload={"source": source.slug, "logo_copied": logo_copied},
    )
    return company


def add_first_people(company: Company, members: list[dict], *, actor, request=None) -> list:
    """Give existing users a membership with the chosen roles (multi-role allowed, E07).

    Departments are not assigned here (a new company may have none yet): the Users screen does that.
    A user's first company becomes their default; an existing default is kept.
    """
    if len(members) > MAX_MEMBERS:
        raise validators.bad("members", f"Add at most {MAX_MEMBERS} people at once.")
    errors: dict[str, list[str]] = {}
    seen: set = set()
    rows = []
    for index, item in enumerate(members):
        user_id = item.get("user_id")
        if user_id in seen:
            errors[f"members.{index}.userId"] = ["This person is listed twice."]
            continue
        seen.add(user_id)
        user = User.objects.filter(pk=user_id, status="active").first()
        if user is None:
            errors[f"members.{index}.userId"] = ["Choose an existing, active person."]
            continue
        roles = sorted(set(item.get("roles") or []))
        if not roles:
            errors[f"members.{index}.roles"] = ["Choose at least one role."]
            continue
        try:
            validate_roles(roles)
        except ValidationFailed:
            errors[f"members.{index}.roles"] = ["Choose from the available roles."]
            continue
        rows.append((user, roles))
    if errors:
        raise ValidationFailed("Some of the people need attention.", field_errors=errors)

    made = []
    for user, roles in rows:
        has_default = CompanyMembership.objects.filter(user=user, is_default=True).exists()
        membership = CompanyMembership(
            user=user,
            company=company,
            roles=roles,
            is_default=not has_default,
            created_by=actor,
            updated_by=actor,
        )
        membership.save()
        made.append(membership)
        record_event(
            event_type="accounts.membership.granted",
            actor=actor,
            company=company,
            subject=user,
            request=request,
            payload={
                "company": company.slug,
                "before": {},
                "after": {
                    "roles": sorted(roles),
                    "department_ids": [],
                    "is_default": membership.is_default,
                },
            },
        )
    if made:
        record_event(
            event_type="companies.init.members",
            actor=actor,
            company=company,
            subject=company,
            request=request,
            payload={"count": len(made), "recommend_hr_admin": not _has_hr_admin(made)},
        )
    return made


def _has_hr_admin(memberships) -> bool:
    return any("hr_admin" in m.roles for m in memberships)


def create_company(*, actor: User, data: dict, request=None) -> tuple[Company, dict]:
    """Create and initialise a company. ``data`` is the validated wizard payload (snake_case).

    Returns ``(company, {"initialised": {...}, "members": n, "warnings": [...]})``.
    """
    if not actor.is_technical_admin:  # the view already refuses; the service does not trust it
        raise Forbidden("Only a technical administrator can create a company.")
    name = _text(data.get("name"), "name", 2, 200)
    legal_name = _text(data.get("legal_name") or "", "legalName", 0, 300)
    address = _text(data.get("address") or "", "address", 0, 1000)
    declaration = (data.get("declaration_text") or "").strip() or DEFAULT_DECLARATION_TEXT
    if not 10 <= len(declaration) <= 1000:
        raise validators.bad("declarationText", "Use between 10 and 1000 characters.")
    slug = validators.normalize_new_slug(data.get("slug"))
    code = validators.normalize_new_code(data.get("code"))
    domains = validators.normalize_domains(data.get("allowed_email_domains"))
    origins = validators.normalize_origins(data.get("allowed_origins"))
    members = list(data.get("members") or [])
    if len(members) > MAX_MEMBERS:
        raise validators.bad("members", f"Add at most {MAX_MEMBERS} people at once.")

    branding = dict(data.get("branding") or {})
    overrides = dict(branding.get("brand_tokens") or {})
    # Validate the overrides before anything is written (the real merge happens later).
    validators.normalize_brand_tokens({}, overrides)

    options = {
        key: dict(data[key])
        for key in ("stages", "email_templates", "offer_templates")
        if data.get(key) is not None
    }
    if data.get("masters") is not None:
        options["masters"] = {"choices": list(data["masters"])}

    with transaction.atomic():
        taken = _taken(slug, code)
        if taken is not None:
            raise taken
        try:
            with transaction.atomic():
                company = Company.objects.create(
                    name=name,
                    legal_name=legal_name,
                    slug=slug,
                    code=code,
                    address=address,
                    allowed_email_domains=domains,
                    allowed_origins=origins,
                    declaration_text=declaration,
                    setup_complete=False,
                    created_by=actor,
                    updated_by=actor,
                )
        except IntegrityError:  # two admins creating the same company at once
            raise _taken(slug, code) or Conflict("That company already exists.") from None
        record_event(
            event_type="companies.company.created",
            actor=actor,
            company=company,
            subject=company,
            request=request,
            payload={"after": snapshot(company, CREATED_FIELDS)},
        )
        try:
            ctx = build_context(actor, company)
            if branding.get("source"):
                source = source_company(ctx, branding, "branding")
                copy_branding(source, company, overrides=overrides, actor=actor, request=request)
            elif overrides:
                company.brand_tokens = validators.normalize_brand_tokens(
                    company.brand_tokens, overrides
                )
                company.save()
            initialised = initialise_company(company, options=options, ctx=ctx, request=request)
            made = add_first_people(company, members, actor=actor, request=request)
        except IntegrityError as exc:
            # Only a unique violation is a lost race (a user's default membership taken by a
            # parallel create, a masters bulk insert against a row added meanwhile). Anything else
            # (a check or foreign key failure) is a bug: re-raised, never called a race. Everything
            # rolls back; the client sends a new Idempotency-Key after a 409, so a retry works
            # (the store keeps the 409 for the old key; AS-282).
            cause = exc.__cause__
            if getattr(cause, "sqlstate", None) != UNIQUE_VIOLATION:
                raise
            diag = getattr(cause, "diag", None)  # the constraint name only, never the values
            log.warning(
                "companies.create.constraint_race",
                slug=slug,
                constraint=getattr(diag, "constraint_name", None),
            )
            raise Conflict(
                "Another change happened at the same time. Nothing was created; please try again.",
                code="CONCURRENT_CHANGE",
            ) from None
        transaction.on_commit(clear_public_origins_cache)

    warnings = []
    if not _has_hr_admin(made):
        warnings.append("NO_HR_ADMIN")  # recommended, never a block (plan 4.2, step 4)
    return company, {"initialised": initialised, "members": len(made), "warnings": warnings}
