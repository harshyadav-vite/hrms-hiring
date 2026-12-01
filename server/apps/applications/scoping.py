"""Row-level scoping of applications (CONTRACTS 5.3, plan "The panel").

An application is visible through its job:

* jobs the user sees by role (``apps.jobs.scoping.staff_jobs``): every application, when the user
  holds the key asked for (``need``);
* jobs the user sees only as a panel member: only applications with at least one non-cancelled
  interview, and only for a key a panel member holds on that job.

Applications of another company are never visible (``NOT_FOUND``, never ``FORBIDDEN``).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef, Q, QuerySet

from apps.applications.models import Application
from apps.interviews.models import Interview
from apps.jobs.scoping import panel_jobs, panel_keys, staff_jobs
from core.errors import Forbidden, NotFound


def _scoped(ctx, need: str | None) -> QuerySet[Application]:
    base = Application.objects.filter(company_id=ctx.company.pk)
    scope = Q(pk__in=[])
    if need is None or ctx.has(need):
        scope |= Q(job_post_id__in=staff_jobs(ctx).values("pk"))
    if need is None or need in (ctx.perms | panel_keys()):
        live_interview = Exists(
            Interview.objects.filter(application_id=OuterRef("pk")).exclude(state="cancelled")
        )
        scope |= Q(job_post_id__in=panel_jobs(ctx).values("pk")) & Q(live_interview)
    return base.filter(scope)


def visible_applications(ctx, *, need: str = "applications.read") -> QuerySet[Application]:
    """Applications the user may see **with the key** ``need`` in the session company.

    Staff (by role) see all applications of their jobs if they hold ``need``. On a job where the
    user is only a panel member, applications with a live interview, if ``need`` is a key a panel
    member holds (``applications.read_panel``, ``applications.notes`` ...) or a role key.
    """
    return _scoped(ctx, need)


def get_application_for(ctx, application_id, *, need: str) -> Application:
    """One application the user may see and act on with ``need``.

    ``NOT_FOUND`` when it does not exist, is another company's, or is outside the user's scope;
    ``FORBIDDEN`` when the user could see it but lacks ``need``.
    """
    try:
        found = _scoped(ctx, need).select_related("job_post").filter(pk=application_id).first()
        if found is not None:
            return found
        visible_at_all = _scoped(ctx, None).filter(pk=application_id).exists()
    except (ValueError, TypeError, ValidationError):  # malformed id
        visible_at_all = False
    if visible_at_all:
        raise Forbidden("You do not have permission to do that on this application.")
    raise NotFound("We could not find that application.")
