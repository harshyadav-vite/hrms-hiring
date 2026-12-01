"""Offer permissions (matrix in CONTRACTS section 4.6)."""

PERMISSIONS: list[tuple[str, str]] = [
    ("offer_templates.manage", "Create and edit offer letter templates"),
    ("offers.view", "View offer letters"),
    ("offers.release", "Release, revise or withdraw an offer letter"),
    ("hiring_record.view", "View the hiring record of a hired candidate"),
]
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": {"offer_templates.manage", "offers.view", "hiring_record.view"},
    "recruiter": {"offers.view"},
    "hiring_manager": {"offer_templates.manage", "offers.view", "offers.release"},
}
PANEL_GRANTS: set[str] = set()
