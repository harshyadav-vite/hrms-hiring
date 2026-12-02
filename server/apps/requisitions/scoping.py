"""Row scoping of requisitions (CONTRACTS 4.6 matrix note, E05, E06).

Who sees which requisitions in the session company:

* technical admin, HR admin, recruiter: every requisition of the company;
* hiring manager: requisitions of their departments (``ctx.department_ids``) and the ones they
  raised themselves;
* anybody else: none.

A requisition of another company, or one the user may not see, is always ``NOT_FOUND`` (never 403).
Every selector and service starts from ``visible_requisitions``.
"""

from __future__ import annotations

from django.db.models import Q, QuerySet

from apps.requisitions.models import Requisition
from core.errors import Forbidden, NotFound

ALL_REQUISITION_ROLES = frozenset({"technical_admin", "hr_admin", "recruiter"})


def company_requisitions(ctx) -> QuerySet[Requisition]:
    return Requisition.objects.filter(company_id=ctx.company.pk)


def visible_requisitions(ctx) -> QuerySet[Requisition]:
    base = company_requisitions(ctx)
    if ctx.is_technical_admin or ctx.roles & ALL_REQUISITION_ROLES:
        return base
    if "hiring_manager" in ctx.roles:
        scope = Q(department_id__in=ctx.department_ids)
        if ctx.user is not None:
            scope |= Q(raised_by_id=ctx.user.pk)
        return base.filter(scope)
    return base.none()


def get_requisition_for(ctx, requisition_id, *, need: str = "requisitions.view") -> Requisition:
    """The requisition if it is visible (404 otherwise), then 403 if the key is missing."""
    try:
        found = visible_requisitions(ctx).select_related("department", "raised_by", "decided_by")
        found = found.filter(pk=requisition_id)
        requisition = found.first()
    except (ValueError, TypeError):  # not a UUID
        requisition = None
    if requisition is None:
        raise NotFound("We could not find that requisition.")
    if not ctx.has(need):
        raise Forbidden("You do not have permission to do that.")
    return requisition
