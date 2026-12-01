"""Assessment (physical test) permissions (matrix in CONTRACTS section 4.6).

``assessments.view`` is also held by a job's panel members on that job (``PANEL_SHARED_KEYS`` in
``apps.jobs.scoping``).
"""

PERMISSIONS: list[tuple[str, str]] = [
    ("assessments.view", "View a job's test set and test scores"),
    ("assessments.manage", "Create and edit a job's test set"),
    ("assessments.answer_key.view", "View test answer keys"),
    ("assessments.score", "Enter test scores"),
]
_OWNERS = {
    "assessments.view",
    "assessments.manage",
    "assessments.answer_key.view",
    "assessments.score",
}
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": set(_OWNERS),
    "recruiter": {"assessments.view"},
    "hiring_manager": set(_OWNERS),
}
PANEL_GRANTS: set[str] = set()
