"""Stage permissions (matrix in CONTRACTS section 4.6)."""

PERMISSIONS: list[tuple[str, str]] = [
    ("stages.manage", "Manage custom pipeline stages and stage templates"),
]
ROLE_GRANTS: dict[str, set[str]] = {"hr_admin": {"stages.manage"}}
PANEL_GRANTS: set[str] = set()
