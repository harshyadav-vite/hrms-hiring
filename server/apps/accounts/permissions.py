"""Accounts permissions. Technical admin only (every key is always held by the technical admin)."""

PERMISSIONS: list[tuple[str, str]] = [
    ("users.manage", "Create users, assign companies and roles, reset passwords"),
]
ROLE_GRANTS: dict[str, set[str]] = {}
PANEL_GRANTS: set[str] = set()
