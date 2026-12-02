"""Messaging permissions (matrix in CONTRACTS section 4.6, AS-09).

``whatsapp.manage`` is held by the technical admin only (no role bundle grants it).
"""

PERMISSIONS: list[tuple[str, str]] = [
    ("email_templates.manage", "Edit the candidate email templates"),
    ("messages.history.view", "See which emails were sent to a candidate (the (i) icon)"),
    ("messages.log.view", "Open the company send log and read any sent message"),
    ("messages.resend", "Resend a message from the send log"),
    ("whatsapp.manage", "Edit the WhatsApp settings"),
]
ROLE_GRANTS: dict[str, set[str]] = {
    "hr_admin": {
        "email_templates.manage",
        "messages.history.view",
        "messages.log.view",
        "messages.resend",
    },
    "recruiter": {"messages.history.view"},
    "hiring_manager": {"messages.history.view"},
}
PANEL_GRANTS: set[str] = set()
