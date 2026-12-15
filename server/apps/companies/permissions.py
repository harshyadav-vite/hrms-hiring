"""Companies permissions. All keys are technical admin only (CONTRACTS section 4.6)."""

PERMISSIONS: list[tuple[str, str]] = [
    ("companies.manage", "Edit company settings, branding, domains and allowed origins"),
    ("senders.manage", "Edit SMTP and IMAP settings and approved sender addresses"),
    ("companies.create", "Add a company, and deactivate or reactivate one (admin area)"),
]
ROLE_GRANTS: dict[str, set[str]] = {}
PANEL_GRANTS: set[str] = set()
