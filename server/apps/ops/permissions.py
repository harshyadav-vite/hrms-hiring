# Technical admin only (CONTRACTS 4.6): no role bundle gets these; the TA holds every key.
PERMISSIONS: list[tuple[str, str]] = [
    ("events.view", "View and export the event log"),
    ("system.health.view", "View system health, job runs, failed jobs and backups"),
]
ROLE_GRANTS: dict[str, set[str]] = {}
PANEL_GRANTS: set[str] = set()
