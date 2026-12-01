"""Application permissions (matrix in CONTRACTS section 4.6, C12, AS-08, AS-09).

``applications.read_panel`` is panel-only (a PANEL key). ``applications.notes`` and
``applications.print`` are also held by a job's panel members on that job
(``PANEL_SHARED_KEYS`` in ``apps.jobs.scoping``).
"""

PERMISSIONS: list[tuple[str, str]] = [
    ("applications.read", "View applications of the jobs you may see"),
    ("applications.read_panel", "View applications scheduled for interview on a job you sit on"),
    ("applications.move", "Move applications between stages"),
    ("applications.reject", "Reject applications"),
    ("applications.restore", "Bring a rejected application back into the pipeline"),
    ("applications.notes", "Read and write internal notes on applications"),
    ("applications.tags", "Tag applications"),
    ("applications.export", "Export applications"),
    ("applications.print", "Print applicant sheets"),
    ("applications.contact.view", "See candidates' email and phone unmasked"),
    ("applications.compensation.view", "See candidates' salary answers"),
]
_TEAM = {
    "applications.read",
    "applications.notes",
    "applications.tags",
    "applications.export",
    "applications.print",
}
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": {
        *_TEAM,
        "applications.move",
        "applications.reject",
        "applications.restore",
        "applications.contact.view",
        "applications.compensation.view",
    },
    "recruiter": {*_TEAM, "applications.move", "applications.reject"},
    "hiring_manager": set(_TEAM),
}
PANEL_GRANTS: set[str] = {"applications.read_panel"}
