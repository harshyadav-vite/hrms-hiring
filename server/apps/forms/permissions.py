"""Form permissions (matrix in CONTRACTS section 4.6, AS-09)."""

PERMISSIONS: list[tuple[str, str]] = [
    ("forms.edit", "Edit a job post's application form"),
    ("forms.templates.manage", "Create and edit form templates"),
]
_BUILDERS = {"forms.edit", "forms.templates.manage"}
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": set(_BUILDERS),
    "recruiter": set(_BUILDERS),
    "hiring_manager": set(_BUILDERS),
}
PANEL_GRANTS: set[str] = set()
