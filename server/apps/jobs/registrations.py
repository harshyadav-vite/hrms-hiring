"""Registry hooks of the jobs app (imported by ``JobsConfig.ready``)."""

from __future__ import annotations

from core import registries

MIN_PANEL = 2


def panel_ready(job) -> list[str]:
    """A job post needs a panel of at least two active users before it goes for review."""
    active = job.panel.filter(status="active").count()
    return [] if active >= MIN_PANEL else ["PANEL_MISSING"]


registries.job_readiness.register("jobs", panel_ready)
