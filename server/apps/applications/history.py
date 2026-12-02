"""The application's entry in the generic history registry (``core.registries.history_subjects``).

A registry entry owns its permission gate and its payload filter, so the generic endpoint knows
nothing about applications: ``can_view(ctx, id)`` answers True or False (404) and raises
``Forbidden`` for a caller who could never read applications; ``filter(items, ctx)`` turns raw
events into plain-language lines. A plain callable registered by another unit still works (gate
only).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError

from apps.applications.selectors import Viewer, readable_applications
from apps.jobs.scoping import panel_jobs
from core.errors import Forbidden


class ApplicationHistory:
    event_subject_type = "applications.application"

    def can_view(self, ctx, subject_id) -> bool:
        if not (ctx.has("applications.read") or panel_jobs(ctx).exists()):
            raise Forbidden("You do not have permission to do this.")
        try:
            return readable_applications(ctx).filter(pk=subject_id).exists()
        except (ValueError, TypeError, ValidationError):
            return False

    def __call__(self, ctx, subject_id) -> bool:  # the registry's gate signature
        return self.can_view(ctx, subject_id)

    def filter(self, items: list[dict], ctx) -> list[dict]:
        """Stage names, not internal keys; no access events (``pii.*``) and no audit-net rows."""
        viewer = Viewer(ctx)
        out = []
        for item in items:
            kind = item["eventType"]
            if kind.startswith("pii.") or kind == "api.mutation":
                continue
            if kind == "applications.application.stage_changed":
                change = (item.get("changes") or {}).get("stage") or {}
                before, after = change.get("before") or "", change.get("after") or ""
                names = {
                    "before": viewer.stage_label(before) if before else "",
                    "after": viewer.stage_label(after),
                }
                item = {
                    **item,
                    "summary": (
                        f"Moved from {names['before']} to {names['after']}"
                        if before
                        else f"Application received ({names['after']})"
                    ),
                    "changes": {
                        "stage": {"before": names["before"] or None, "after": names["after"]}
                    },
                }
            out.append(item)
        return out
