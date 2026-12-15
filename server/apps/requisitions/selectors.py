"""Reads for requisitions: list filters, wire payloads and the actions a viewer may take.

Every query starts from ``scoping.visible_requisitions`` (company, and department / raiser rules
for a hiring manager). Payloads are hand-built dicts in wire shape (snake_case here; the camelCase
renderer converts them).
"""

from __future__ import annotations

from django.db.models import QuerySet

from apps.requisitions.models import REQ_REASONS, REQ_STATES, Requisition
from apps.requisitions.scoping import get_requisition_for, visible_requisitions
from core.filters import DateRangeFilter, EnumFilter, FilterSpec, RelationFilter

FILTER_SPEC = FilterSpec(
    fields={
        "state": EnumFilter("state", choices=tuple(REQ_STATES)),
        "reason": EnumFilter("reason", choices=tuple(REQ_REASONS)),
        "department": RelationFilter("department_id"),
        "raisedBy": RelationFilter("raised_by_id"),
        "targetJoining": DateRangeFilter("target_joining"),
        "createdAt": DateRangeFilter("created_at"),
    },
    search=["number", "role_title"],
    sort={
        "number": "number",
        "roleTitle": "role_title",
        "department": "department__name",
        "openings": "openings",
        "budgetMax": "budget_max",
        "targetJoining": "target_joining",
        "state": "state",
        "raisedBy": "raised_by__full_name",
        "createdAt": "created_at",
    },
    default_sort="-created_at",
)


def listing(ctx) -> QuerySet[Requisition]:
    return visible_requisitions(ctx).select_related("department", "raised_by", "decided_by")


def get_detail(ctx, requisition_id) -> Requisition:
    return get_requisition_for(ctx, requisition_id, need="requisitions.view")


def allowed_actions(ctx, req: Requisition) -> dict[str, bool]:
    """What the viewer may do right now (state, key and separation of duties). The services
    enforce the same rules; this only lets the screen show the right buttons."""
    mine = ctx.actor is not None and req.raised_by_id == ctx.actor.pk
    own_ok = mine or ctx.is_technical_admin
    can_decide = ctx.has("requisitions.approve") and (not mine or ctx.is_technical_admin)
    editable = req.state in (Requisition.STATE_DRAFT, Requisition.STATE_RETURNED)
    return {
        "edit": ctx.has("requisitions.create") and own_ok and editable,
        "submit": ctx.has("requisitions.create") and own_ok and editable,
        "approve": can_decide and req.state == Requisition.STATE_SUBMITTED,
        "return": can_decide and req.state == Requisition.STATE_SUBMITTED,
        "close": ctx.has("requisitions.approve") and req.state == Requisition.STATE_APPROVED,
    }


def to_payload(ctx, req: Requisition) -> dict:
    return {
        "id": str(req.pk),
        "number": req.number,
        "department_id": str(req.department_id),
        "department_name": req.department.name,
        "department_code": req.department.code,
        "role_title": req.role_title,
        "grade": req.grade,
        "openings": req.openings,
        "reason": req.reason,
        "replacing_whom": req.replacing_whom,
        "former_employee_name": req.former_employee_name,
        "former_employee_id": req.former_employee_id,
        "justification": req.justification,
        "budget_min": req.budget_min,
        "budget_max": req.budget_max,
        "target_joining": req.target_joining,
        "state": req.state,
        "locked": req.state in (Requisition.STATE_APPROVED, Requisition.STATE_CLOSED),
        "raised_by_id": str(req.raised_by_id),
        "raised_by_name": req.raised_by.full_name,
        "decided_by_id": str(req.decided_by_id) if req.decided_by_id else None,
        "decided_by_name": req.decided_by.full_name if req.decided_by_id else None,
        "decided_at": req.decided_at,
        "decision_note": req.decision_note,
        "created_at": req.created_at,
        "updated_at": req.updated_at,
        "actions": allowed_actions(ctx, req),
    }


def payload_for_id(ctx, requisition_id) -> dict:
    """Fresh payload of one requisition (used after a write)."""
    return to_payload(ctx, listing(ctx).get(pk=requisition_id))
