"""Staff notifications of the requisition workflow (CONTRACTS 4.17).

* submit: the people who may approve in this company are told (``requisition.awaiting_approval``);
* approve / return: the person who raised it is told (``requisition.decided``).

Technical admins hold every key but belong to no company's hiring team, so only active members of
the company are told. The raiser is never told about their own submit.
"""

from __future__ import annotations

from apps.accounts.models import CompanyMembership
from apps.notifications.selectors import users_with_permission
from apps.notifications.services.notify import notify
from apps.requisitions.models import Requisition


def requisition_link(requisition: Requisition) -> str:
    return f"/c/{requisition.company.slug}/requisitions/{requisition.pk}"


def _round_key(requisition: Requisition) -> str:
    """Changes with every state change, so a resubmission notifies again but a retry does not."""
    return f"{requisition.pk}:{requisition.updated_at.timestamp():.6f}"


def notify_awaiting_approval(ctx, requisition: Requisition) -> int:
    candidates = users_with_permission(requisition.company_id, "requisitions.approve")
    members = set(
        CompanyMembership.objects.filter(
            company_id=requisition.company_id, status="active", user_id__in=candidates
        ).values_list("user_id", flat=True)
    )
    recipients = [u for u in candidates if u in members and u != requisition.raised_by_id]
    return notify(
        company_id=requisition.company_id,
        user_ids=recipients,
        type="requisition.awaiting_approval",
        title=f"Requisition {requisition.number} is waiting for your approval",
        body=(
            f"{requisition.role_title} ({requisition.department.name}), "
            f"{requisition.openings} opening(s)."
        ),
        link=requisition_link(requisition),
        actor=ctx.actor,
        dedupe_key=f"requisition.awaiting_approval:{_round_key(requisition)}",
    )


def notify_decided(ctx, requisition: Requisition, *, decision: str, comment: str = "") -> int:
    if ctx.actor is not None and ctx.actor.pk == requisition.raised_by_id:
        return 0  # a technical admin deciding their own requisition (C14 override) needs no ping
    verb = "approved" if decision == "approved" else "returned"
    body = comment or f"{requisition.role_title} ({requisition.department.name})."
    return notify(
        company_id=requisition.company_id,
        user_ids=[requisition.raised_by_id],
        type="requisition.decided",
        title=f"Requisition {requisition.number} was {verb}",
        body=body,
        link=requisition_link(requisition),
        actor=ctx.actor,
        dedupe_key=f"requisition.decided:{_round_key(requisition)}",
    )
