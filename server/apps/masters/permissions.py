"""Masters permissions (matrix in CONTRACTS section 4.6; AS-09: only HR admin edits masters)."""

PERMISSIONS: list[tuple[str, str]] = [
    ("masters.view", "View departments, locations, employment types and rejection reasons"),
    ("masters.manage", "Create and edit master lists"),
]
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": {"masters.view", "masters.manage"},
    "recruiter": {"masters.view"},
    "hiring_manager": {"masters.view"},
    "panel_member": {"masters.view"},
}
PANEL_GRANTS: set[str] = set()
