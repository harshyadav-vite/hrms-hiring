"""Document permissions (matrix in CONTRACTS section 4.6, AS-09).

``documents.view`` is a "panel-also" key: held through the role bundles *and* by a job's panel
members on that job.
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
PANEL_GRANTS: set[str] = {"documents.view"}
PANEL_ALSO_GRANTS: set[str] = {"documents.view"}
