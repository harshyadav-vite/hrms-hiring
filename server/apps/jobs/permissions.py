"""Job post permissions (matrix in CONTRACTS section 4.6, AS-24). Rows are scoped by
``apps.jobs.scoping``."""

PERMISSIONS: list[tuple[str, str]] = [
    ("jobs.view", "View job posts"),
    ("jobs.create", "Create, edit and clone draft job posts"),
    ("jobs.submit_review", "Submit a job post for review"),
    ("jobs.approve", "Approve a job post or send it back"),
    ("jobs.publish", "Publish, pause, close, reopen and archive job posts"),
    (
        "jobs.defaults.manage",
        "Choose the defaults a job made from a rehire requisition starts with",
    ),
]
_AUTHOR = {"jobs.view", "jobs.create", "jobs.submit_review"}
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": {*_AUTHOR, "jobs.approve", "jobs.publish", "jobs.defaults.manage"},
    "recruiter": set(_AUTHOR),
    "hiring_manager": set(_AUTHOR),
}
PANEL_GRANTS: set[str] = set()
