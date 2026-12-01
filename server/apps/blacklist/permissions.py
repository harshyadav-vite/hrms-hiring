"""Blacklist permissions (matrix in CONTRACTS section 4.6)."""

PERMISSIONS: list[tuple[str, str]] = [
    ("blacklist.manage", "Add to and remove from the blacklist"),
]
ROLE_GRANTS: dict[str, set[str]] = {"hr_admin": {"blacklist.manage"}}
PANEL_GRANTS: set[str] = set()
