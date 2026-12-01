"""Document permissions (matrix in CONTRACTS section 4.6, AS-09).

``documents.view`` is also held by a job's panel members on that job: see ``PANEL_SHARED_KEYS`` in
``apps.jobs.scoping`` (the registry does not allow a key in both a role bundle and PANEL_GRANTS).
"""

PERMISSIONS: list[tuple[str, str]] = [
    ("checklists.manage", "Create and edit document checklists and templates"),
    ("documents.view", "View documents requested from candidates"),
    ("documents.request", "Request documents from a candidate"),
    ("documents.verify", "Verify, or send back, a candidate's documents"),
    ("documents.cancel", "Cancel a sent document request"),
]
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": {
        "checklists.manage",
        "documents.view",
        "documents.request",
        "documents.verify",
        "documents.cancel",
    },
    "recruiter": {"documents.view"},
    "hiring_manager": {
        "checklists.manage",
        "documents.view",
        "documents.request",
        "documents.verify",
    },
}
PANEL_GRANTS: set[str] = set()
