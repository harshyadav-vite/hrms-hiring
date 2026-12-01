"""Companies permissions. Technical admin only; settings screens arrive with U05."""

PERMISSIONS: list[tuple[str, str]] = [
    ("companies.manage", "Edit company settings, branding, domains and allowed origins"),
]
ROLE_GRANTS: dict[str, set[str]] = {}
PANEL_GRANTS: set[str] = set()
