"""User lifecycle: deactivate, reactivate, the 90-day dormancy rule and the last-technical-admin
guard (C05, brief C3). Create / edit / company access are added in the users admin checkpoint.

Users and memberships are never deleted. Deactivating ends every session at once.
"""

from __future__ import annotations

import datetime as dt

import structlog
from django.db import IntegrityError, transaction
from django.db.models.functions import Greatest
from django.utils import timezone

from apps.accounts.models import CompanyMembership, User, validate_roles
from apps.accounts.services import passwords, sessions
from apps.companies.models import Company
from apps.masters.models import Department
from core.base_models import check_unchanged, diff_changed, snapshot
from core.errors import Conflict, DomainError, StateNotAllowed, ValidationFailed
from core.events import record_event

log = structlog.get_logger("hrms.accounts")

DORMANT_DAYS = 90
DORMANT_REASON = "No sign-in for 90 days"


def ensure_another_technical_admin(user: User) -> None:
    """Refuse to remove the last active technical admin (deactivate or demote). The rows are locked
    so two concurrent requests cannot each think the other admin remains."""
    others = (
        User.objects.select_for_update()
        .filter(is_technical_admin=True, status=User.STATUS_ACTIVE)
        .exclude(pk=user.pk)
        .values_list("pk", flat=True)
    )
    if not list(others):
        raise Conflict(
            "This is the last active technical admin. Make another one first.",
            code="LAST_TECHNICAL_ADMIN",
        )


def deactivate_user(
    target: User,
    *,
    reason: str,
    actor: User | None,
    request=None,
    source: str | None = None,
    expected_updated_at=None,
) -> User:
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=target.pk)
        check_unchanged(user, expected_updated_at)
        if not user.is_active:
            raise StateNotAllowed("This user is already deactivated.")
        if user.is_technical_admin:
            ensure_another_technical_admin(user)
        if actor is not None and actor.pk == user.pk:
            raise StateNotAllowed("You cannot deactivate your own account.")
        user.status = User.STATUS_INACTIVE
        user.deactivated_at = timezone.now()
        user.deactivated_by = actor
        user.deactivation_reason = reason
        user.updated_by = actor
        user.save(
            update_fields=[
                "status",
                "deactivated_at",
                "deactivated_by",
                "deactivation_reason",
                "updated_by",
                "updated_at",
            ]
        )
        sessions.end_all_sessions(user, "deactivated")
        record_event(
            event_type="accounts.user.deactivated",
            actor=actor,
            subject=user,
            request=request,
            source=source,
            payload={
                "reason": reason,
                "before": {"status": "active"},
                "after": {"status": "inactive"},
            },
        )
    return user


def reactivate_user(target: User, *, actor: User, request=None, expected_updated_at=None) -> User:
    """Bring a deactivated account back. The dormancy clock restarts from now."""
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=target.pk)
        check_unchanged(user, expected_updated_at)
        if user.is_active:
            raise StateNotAllowed("This user is already active.")
        user.status = User.STATUS_ACTIVE
        user.deactivated_at, user.deactivated_by, user.deactivation_reason = None, None, ""
        user.reactivated_at = timezone.now()
        user.updated_by = actor
        user.save(
            update_fields=[
                "status",
                "deactivated_at",
                "deactivated_by",
                "deactivation_reason",
                "reactivated_at",
                "updated_by",
                "updated_at",
            ]
        )
        record_event(
            event_type="accounts.user.reactivated",
            actor=actor,
            subject=user,
            request=request,
            payload={"before": {"status": "inactive"}, "after": {"status": "active"}},
        )
    return user


def deactivate_dormant_users(now: dt.datetime | None = None) -> dict:
    """Deactivate active, non-technical-admin users whose last sign-in (or creation, or
    reactivation) is more than 90 days ago. One event per user. Safe to run twice."""
    now = now or timezone.now()
    cutoff = now - dt.timedelta(days=DORMANT_DAYS)
    candidates = list(
        User.objects.filter(status=User.STATUS_ACTIVE, is_technical_admin=False)
        .annotate(last_activity=Greatest("created_at", "last_login_at", "reactivated_at"))
        .filter(last_activity__lt=cutoff)
    )
    done = 0
    for user in candidates:
        try:
            deactivate_user(user, reason=DORMANT_REASON, actor=None, source="celery")
            done += 1
        except DomainError:
            log.info("accounts.dormant_skipped", user_id=str(user.pk))
    return {"checked": len(candidates), "deactivated": done}


# --- create / edit ---

MEMBERSHIP_FIELDS = ("roles", "department_ids", "is_default")


def _unique_errors(email: str | None, employee_id: str | None, exclude_pk=None) -> dict:
    errors: dict[str, list[str]] = {}
    others = User.objects.exclude(pk=exclude_pk) if exclude_pk else User.objects.all()
    if email is not None and others.filter(email=email).exists():
        errors["email"] = ["Another user already has this email address."]
    if employee_id is not None and others.filter(employee_id=employee_id).exists():
        errors["employeeId"] = ["Another user already has this employee ID."]
    return errors


def _raise_unique(errors: dict) -> None:
    if errors:
        raise ValidationFailed("Some details need attention.", field_errors=errors)


def _clean_identity(full_name: str | None, email: str | None, employee_id: str | None):
    return (
        None if full_name is None else full_name.strip(),
        None if email is None else sessions.normalise_email(email),
        None if employee_id is None else employee_id.strip(),
    )


def create_user(
    *,
    full_name: str,
    email: str,
    employee_id: str,
    initial_password: str | None,
    is_technical_admin: bool = False,
    companies: list[dict] | None = None,
    actor: User | None,
    request=None,
    source: str | None = None,
    extra_event: dict | None = None,
) -> User:
    """New staff user. The administrator sets the initial password and the person must change it
    at first sign-in (AS-11). ``initial_password=None`` (imports) leaves it unusable: the person
    gets in through "forgot password" or an administrator reset. Nothing returns the password."""
    full_name, email, employee_id = _clean_identity(full_name, email, employee_id)
    if initial_password is not None:
        passwords.validate_new_password(
            initial_password, field="initialPassword", email=email, full_name=full_name
        )
    _raise_unique(_unique_errors(email, employee_id))
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email,
                initial_password,
                full_name=full_name,
                employee_id=employee_id,
                is_technical_admin=is_technical_admin,
                must_change_password=True,
                created_by=actor,
                updated_by=actor,
            )
            record_event(
                event_type="accounts.user.created",
                actor=actor,
                subject=user,
                request=request,
                source=source,
                payload={
                    "email": email,
                    "employee_id": employee_id,
                    "is_technical_admin": is_technical_admin,
                    **(extra_event or {}),
                },
            )
            if companies:
                set_companies(user, companies, actor=actor, request=request, source=source)
    except IntegrityError:  # lost a race with another create: report it as a field error
        _raise_unique(
            _unique_errors(email, employee_id) or {"email": ["This user already exists."]}
        )
        raise
    return user


def update_user(
    target: User, *, changes: dict, expected_updated_at=None, actor: User, request=None
) -> User:
    """Edit name, email, employee id or the technical-admin flag. Demoting the last active
    technical admin is refused. A no-op changes nothing and records nothing."""
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=target.pk)
        check_unchanged(user, expected_updated_at)
        full_name, email, employee_id = _clean_identity(
            changes.get("full_name"), changes.get("email"), changes.get("employee_id")
        )
        wanted = {
            "full_name": full_name,
            "email": email,
            "employee_id": employee_id,
            "is_technical_admin": changes.get("is_technical_admin"),
        }
        wanted = {k: v for k, v in wanted.items() if v is not None and v != getattr(user, k)}
        if not wanted:
            return user
        _raise_unique(_unique_errors(wanted.get("email"), wanted.get("employee_id"), user.pk))
        if wanted.get("is_technical_admin") is False and user.is_active:
            ensure_another_technical_admin(user)
        before = snapshot(user, wanted)
        for field, value in wanted.items():
            setattr(user, field, value)
        user.updated_by = actor
        try:
            with transaction.atomic():  # savepoint: later queries must not run in an aborted tx
                user.save(update_fields=[*wanted, "updated_by", "updated_at"])
        except IntegrityError:
            _raise_unique(_unique_errors(email, employee_id, user.pk))
            raise
        if "email" in wanted:
            passwords.expire_reset_links(user)  # a link mailed to the old address must not work
        record_event(
            event_type="accounts.user.updated",
            actor=actor,
            subject=user,
            request=request,
            payload=diff_changed(before, snapshot(user, wanted)),
        )
    return user


# --- company access ---


def _membership_state(membership: CompanyMembership) -> dict:
    return {
        "roles": sorted(membership.roles),
        "department_ids": sorted(str(d.id) for d in membership.departments.all()),
        "is_default": membership.is_default,
    }


def _clean_companies(companies: list[dict]) -> list[dict]:
    """Validate the requested access set and resolve companies and departments."""
    errors: dict[str, list[str]] = {}
    slugs = [c["slug"].strip().lower() for c in companies]
    if len(set(slugs)) != len(slugs):
        raise ValidationFailed(
            "A company can be listed only once.",
            field_errors={"companies": ["A company can be listed only once."]},
        )
    found = {c.slug: c for c in Company.objects.filter(slug__in=slugs, status="active")}
    cleaned: list[dict] = []
    for index, (slug, item) in enumerate(zip(slugs, companies, strict=True)):
        company = found.get(slug)
        if company is None:
            errors[f"companies.{index}.slug"] = ["Choose an existing, active company."]
            continue
        roles = sorted(set(item.get("roles") or []))
        if not roles:
            errors[f"companies.{index}.roles"] = ["Choose at least one role."]
        else:
            try:
                validate_roles(roles)
            except ValidationFailed as exc:
                errors[f"companies.{index}.roles"] = exc.field_errors["roles"]
        department_ids = sorted({str(d) for d in item.get("department_ids") or []})
        if department_ids:
            ok = Department.objects.filter(
                company=company, status="active", id__in=department_ids
            ).count()
            if ok != len(department_ids):
                errors[f"companies.{index}.departmentIds"] = [
                    "Choose departments that belong to this company."
                ]
        cleaned.append(
            {
                "company": company,
                "roles": roles,
                "department_ids": department_ids,
                "is_default": bool(item.get("is_default")),
            }
        )
    if cleaned and not errors:
        defaults = [c for c in cleaned if c["is_default"]]
        if not defaults and len(cleaned) == 1:
            cleaned[0]["is_default"] = True
        elif len(defaults) != 1:
            errors["companies"] = ["Choose exactly one default company."]
    if errors:
        raise ValidationFailed("Some details need attention.", field_errors=errors)
    return cleaned


def set_companies(
    target: User, companies: list[dict], *, actor: User | None, request=None, source=None
) -> list[CompanyMembership]:
    """Replace the user's company access with exactly this set (never deletes: removed access is
    deactivated). Roles must be known, departments must belong to the company, and exactly one
    company is the default. Takes effect on the user's next request."""
    cleaned = _clean_companies(companies)
    now = timezone.now()
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=target.pk)
        existing = {
            m.company_id: m
            for m in CompanyMembership.objects.select_for_update(of=("self",))
            .filter(user=user, status="active")
            .select_related("company")
            .prefetch_related("departments")
        }
        wanted_ids = {c["company"].id for c in cleaned}

        def emit(kind, company, before, after):
            record_event(
                event_type=f"accounts.membership.{kind}",
                actor=actor,
                company=company,
                subject=user,
                request=request,
                source=source,
                payload={"company": company.slug, "before": before, "after": after},
            )

        for company_id, membership in existing.items():
            if company_id in wanted_ids:
                continue
            before = _membership_state(membership)
            membership.status = CompanyMembership.STATUS_INACTIVE
            membership.is_default = False
            membership.deactivated_at, membership.deactivated_by = now, actor
            membership.deactivation_reason = "Access removed by an administrator"
            membership.updated_by = actor
            membership.save()
            emit("removed", membership.company, before, {})
        desired_default = next((c["company"].id for c in cleaned if c["is_default"]), None)
        CompanyMembership.objects.filter(user=user, is_default=True).exclude(
            company_id=desired_default
        ).update(is_default=False)  # free the default slot before another membership takes it

        result: list[CompanyMembership] = []
        for item in cleaned:
            company = item["company"]
            membership = existing.get(company.id)
            after = {k: item[k] for k in MEMBERSHIP_FIELDS}
            if membership is None:
                membership = CompanyMembership(
                    user=user, company=company, created_by=actor, updated_by=actor
                )
                membership.roles = item["roles"]
                membership.is_default = item["is_default"]
                membership.save()
                membership.departments.set(item["department_ids"])
                emit("granted", company, {}, after)
            else:
                before = _membership_state(membership)
                if before != after:
                    membership.roles = item["roles"]
                    membership.is_default = item["is_default"]
                    membership.updated_by = actor
                    membership.save()
                    membership.departments.set(item["department_ids"])
                    emit("changed", company, before, after)
            result.append(membership)
    return result
