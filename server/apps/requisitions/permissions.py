"""Requisition permissions (matrix in CONTRACTS section 4.6)."""

PERMISSIONS: list[tuple[str, str]] = [
    ("requisitions.view", "View requisitions"),
    ("requisitions.create", "Raise and edit requisitions"),
    ("requisitions.approve", "Approve or return requisitions"),
]
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": {"requisitions.view", "requisitions.create", "requisitions.approve"},
    "recruiter": {"requisitions.view"},
    # rows are narrowed to own departments and own requisitions by the selectors (U11)
    "hiring_manager": {"requisitions.view", "requisitions.create"},
}
PANEL_GRANTS: set[str] = set()
