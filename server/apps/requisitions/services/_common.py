"""Shared pieces of the requisition services: field rules, snapshots, locking, SoD."""

from __future__ import annotations

import datetime as dt
import decimal
import re
import uuid
from typing import Any

from apps.masters.models import Department
from apps.requisitions.models import REQ_REASONS, Requisition
from apps.requisitions.scoping import visible_requisitions
from core.base_models import snapshot
from core.errors import Forbidden, NotFound, ValidationFailed
from core.events import record_event

EVENT_PREFIX = "requisitions.requisition"
# What the history shows. The department is recorded by name and the decider is the event's
# actor, so a timeline reads as words rather than ids.
SNAPSHOT_FIELDS = (
    "number",
    "role_title",
    "grade",
    "openings",
    "reason",
    "replacing_whom",
    "former_employee_name",
    "former_employee_id",
    "justification",
    "budget_min",
    "budget_max",
    "target_joining",
    "state",
    "decision_note",
)
LIMITS = {
    "role_title": 200,
    "grade": 60,
    "replacing_whom": 200,
    "former_employee_name": 200,
    "former_employee_id": 40,
    "justification": 5000,
    "comment": 1000,
}
MAX_OPENINGS = 1000
MAX_BUDGET = 10_000_000_000  # INR per annum; far above any real salary, below bigint
SOD_OVERRIDE_KEY = "approvals.override_sod"
# A former employee ID is a code (letters, digits, space and - / _ .). A name is free text, but
# not markup or control characters (it reaches screens and exports).
FORMER_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ./_-]*$")
FORMER_NAME_FORBIDDEN = re.compile(r"[<>\x00-\x1f\x7f]")
REASON_LABELS = [label for _value, label in Requisition.REASON_CHOICES]


def tidy(value: Any) -> str:
    return re.sub(r"[ \t]+", " ", str(value if value is not None else "")).strip()


def snap(requisition: Requisition) -> dict:
    out = snapshot(requisition, SNAPSHOT_FIELDS)
    out["department"] = requisition.department.name
    return out


def event_type(verb: str) -> str:
    return f"{EVENT_PREFIX}.{verb}"


def lock_requisition(ctx, requisition_id) -> Requisition:
    """Row-locked requisition inside the caller's ``atomic()``; 404 if not visible to ``ctx``."""
    try:
        uuid.UUID(str(requisition_id))
    except (ValueError, TypeError, AttributeError):
        raise NotFound("We could not find that requisition.") from None
    requisition = visible_requisitions(ctx).select_for_update().filter(pk=requisition_id).first()
    if requisition is None:
        raise NotFound("We could not find that requisition.")
    return requisition


def require_key(ctx, key: str) -> None:
    if not ctx.has(key):
        raise Forbidden("You do not have permission to do that.")


def require_raiser(ctx, requisition: Requisition) -> None:
    """Only the person who raised a requisition edits and submits it (a technical admin may too)."""
    if ctx.is_technical_admin:
        return
    if ctx.actor is None or requisition.raised_by_id != ctx.actor.pk:
        raise Forbidden("Only the person who raised this requisition can change or submit it.")


def check_separation_of_duties(ctx, requisition: Requisition, request, *, decision: str) -> dict:
    """C14: the raiser cannot approve or return their own requisition. A technical admin may; that
    is recorded. Returns the extras for the decision event's payload (``{}`` when no override).
    Call inside ``atomic()``; the override event is written here."""
    if ctx.actor is None:
        raise Forbidden("A decision needs a signed-in person.")
    if requisition.raised_by_id != ctx.actor.pk:
        return {}
    if not ctx.is_technical_admin:
        raise Forbidden(
            "You cannot approve or return a requisition you raised yourself.",
            code="SELF_APPROVAL_NOT_ALLOWED",
        )
    record_event(
        event_type=event_type("sod_overridden"),
        actor=ctx.actor,
        company=ctx.company,
        subject=requisition,
        payload={"decision": decision, "override": SOD_OVERRIDE_KEY, "number": requisition.number},
        request=request,
        source=ctx.source,
    )
    return {"override": SOD_OVERRIDE_KEY}


def clean_comment(raw: Any, *, required: bool, field: str = "comment") -> str:
    text = tidy(raw)
    if required and not text:
        raise ValidationFailed(
            "Say why, so the person knows what to change.",
            field_errors={field: ["Enter a comment."]},
        )
    if len(text) > LIMITS["comment"]:
        raise ValidationFailed(
            "That comment is too long.",
            field_errors={field: [f"Use {LIMITS['comment']:,} characters or fewer."]},
        )
    return text


# --- field validation ---


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _int(value: Any, field: str, errors: dict, *, minimum: int, maximum: int, label: str):
    if _blank(value):
        return None
    if isinstance(value, bool):
        errors[field] = [f"Enter a whole number for {label}."]
        return None
    try:
        number = decimal.Decimal(str(value).replace(",", "").strip())
        if not number.is_finite() or number != number.to_integral_value():
            raise decimal.InvalidOperation
    except decimal.InvalidOperation:
        errors[field] = [f"Enter a whole number for {label}."]
        return None
    result = int(number)
    if result < minimum or result > maximum:
        errors[field] = [f"Enter {label} between {minimum:,} and {maximum:,}."]
        return None
    return result


def _date(value: Any, errors: dict):
    if _blank(value):
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value).strip())
    except ValueError:
        errors["target_joining"] = ["Use a valid date."]
        return None


def _department(company, value: Any, errors: dict, *, current_id=None):
    """An active department of the company; the current one stays allowed even if now inactive."""
    if _blank(value):
        errors["department"] = ["Choose a department."]
        return None
    if isinstance(value, Department):
        value = value.pk
    try:
        dept_id = uuid.UUID(str(value))
    except ValueError:
        errors["department"] = ["Choose a department from the list."]
        return None
    dept = Department.objects.filter(company=company, pk=dept_id).first()
    if dept is None or (dept.status != "active" and dept.pk != current_id):
        errors["department"] = ["Choose a department from the list."]
        return None
    return dept


def clean_fields(ctx, data: dict, *, current: Requisition | None = None) -> dict:
    """Validated values for every editable field, from ``data`` over ``current`` (for an edit).

    Rules: role title required; openings 1 or more; budget a whole number of rupees per annum with
    min <= max; a replacement needs justification, grade and replacing_whom (F01); a rehire needs
    justification, former_employee_name and former_employee_id; other reasons carry none of the
    reason-specific fields. Raises ``VALIDATION_ERROR`` with ``fieldErrors`` keyed by field.
    """
    errors: dict[str, list[str]] = {}

    def pick(name: str):
        if name in data:
            return data[name]
        return getattr(current, name) if current is not None else None

    out: dict[str, Any] = {}
    out["department"] = _department(
        ctx.company,
        pick("department"),
        errors,
        current_id=current.department_id if current is not None else None,
    )
    for name in (
        "role_title",
        "grade",
        "replacing_whom",
        "former_employee_name",
        "former_employee_id",
    ):
        text = tidy(pick(name))
        if len(text) > LIMITS[name]:
            errors[name] = [f"Use {LIMITS[name]:,} characters or fewer."]
        out[name] = text
    justification = str(pick("justification") or "").strip()
    if len(justification) > LIMITS["justification"]:
        errors["justification"] = [f"Use {LIMITS['justification']:,} characters or fewer."]
    out["justification"] = justification
    if not out["role_title"] and "role_title" not in errors:
        errors["role_title"] = ["Enter the role title."]

    openings = _int(
        pick("openings"), "openings", errors, minimum=1, maximum=MAX_OPENINGS, label="openings"
    )
    if openings is None and "openings" not in errors:
        errors["openings"] = ["Enter how many people you need (1 or more)."]
    out["openings"] = openings

    reason = tidy(pick("reason")) or Requisition.REASON_NEW_ROLE
    if reason not in REQ_REASONS:
        errors["reason"] = [f"Choose one of: {', '.join(REASON_LABELS)}."]
    out["reason"] = reason

    low = _int(
        pick("budget_min"), "budget_min", errors, minimum=0, maximum=MAX_BUDGET, label="a budget"
    )
    high = _int(
        pick("budget_max"), "budget_max", errors, minimum=0, maximum=MAX_BUDGET, label="a budget"
    )
    if low is not None and high is not None and low > high:
        errors["budget_max"] = ["The highest budget cannot be lower than the lowest."]
    out["budget_min"], out["budget_max"] = low, high
    out["target_joining"] = _date(pick("target_joining"), errors)

    if reason == Requisition.REASON_REHIRE:
        if not out["justification"] and "justification" not in errors:
            errors["justification"] = ["Explain why this person is being rehired."]
        name, code = out["former_employee_name"], out["former_employee_id"]
        if not name and "former_employee_name" not in errors:
            errors["former_employee_name"] = ["Enter the former employee's name."]
        elif name and "former_employee_name" not in errors and FORMER_NAME_FORBIDDEN.search(name):
            errors["former_employee_name"] = ["Use letters, spaces and ordinary punctuation only."]
        if not code and "former_employee_id" not in errors:
            errors["former_employee_id"] = ["Enter the former employee ID."]
        elif code and "former_employee_id" not in errors and not FORMER_ID_PATTERN.match(code):
            errors["former_employee_id"] = [
                "Use letters, digits, spaces and - / _ . only, starting with a letter or digit."
            ]
    if reason == Requisition.REASON_REPLACEMENT:  # F01
        for name, message in (
            ("justification", "Explain why this replacement is needed."),
            ("grade", "Enter the grade or level."),
            ("replacing_whom", "Enter whom this role replaces."),
        ):
            if not out[name] and name not in errors:
                errors[name] = [message]
    else:
        out["replacing_whom"] = ""
    if reason != Requisition.REASON_REHIRE:  # the former employee belongs to a rehire only
        out["former_employee_name"] = out["former_employee_id"] = ""

    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return out


SUBMIT_REQUIRED = {
    "budget_min": "Enter the lowest budget before submitting.",
    "budget_max": "Enter the highest budget before submitting.",
    "target_joining": "Enter the target joining date before submitting.",
}


def require_complete_for_submit(requisition: Requisition) -> None:
    errors = {
        name: [message]
        for name, message in SUBMIT_REQUIRED.items()
        if getattr(requisition, name) in (None, "")
    }
    if errors:
        raise ValidationFailed(
            "Complete the requisition before submitting it.", field_errors=errors
        )


def save_and_log(requisition: Requisition, ctx, request, verb: str, before: dict, **extra) -> dict:
    """Save and write ``requisitions.requisition.<verb>`` with the changed fields before/after."""
    requisition.updated_by = ctx.actor
    requisition.save()
    after = snap(requisition)
    changed = {k: v for k, v in after.items() if before.get(k) != v}
    record_event(
        event_type=event_type(verb),
        actor=ctx.actor,
        company=ctx.company,
        subject=requisition,
        payload={
            "before": {k: before.get(k) for k in changed},
            "after": changed,
            "number": requisition.number,
            **extra,
        },
        request=request,
        source=ctx.source,
    )
    return changed
