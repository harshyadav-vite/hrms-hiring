"""Interview permissions (matrix in CONTRACTS section 4.6, H09, H13, H14, AS-08).

``interviews.decide`` and ``salary.forward`` are panel-only. ``interviews.packet.view`` is a
"panel-also" key: held through the role bundles *and* by a job's panel members on that job.
The ``panel_member`` role itself only gets ``interviews.view`` (and ``masters.view``): "my
interviews".
"""

PERMISSIONS: list[tuple[str, str]] = [
    ("interviews.view", "View interviews"),
    ("interviews.manage", "Schedule, reschedule, cancel interviews and set the candidate's reply"),
    ("interviews.attendance", "Mark candidates present or absent"),
    ("interviews.packet.view", "Open the interview packet"),
    ("interviews.decide", "Record the panel's decision and score"),
    ("salary.forward", "Forward the salary negotiated in an interview to the HR admin"),
    ("salary.view", "View negotiated salary"),
]
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": {
        "interviews.view",
        "interviews.manage",
        "interviews.attendance",
        "interviews.packet.view",
        "salary.view",
    },
    "recruiter": {
        "interviews.view",
        "interviews.manage",
        "interviews.attendance",
        "interviews.packet.view",
    },
    "hiring_manager": {"interviews.view", "interviews.attendance", "interviews.packet.view"},
    "panel_member": {"interviews.view"},
}
PANEL_GRANTS: set[str] = {"interviews.decide", "salary.forward", "interviews.packet.view"}
PANEL_ALSO_GRANTS: set[str] = {"interviews.packet.view"}
