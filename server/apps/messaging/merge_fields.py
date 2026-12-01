"""The merge fields of each candidate email type (CONTRACTS 4.16) and sample values for previews.

The template context is a plain dict of strings (lists of strings or of small dicts for
``items``), never a model instance. Dates read ``30 Nov 2026`` and times ``02:30 PM`` (D01, D02).
Negotiated salary is in no context: no email type carries it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.conf import settings

from core.messaging import EMAIL_TYPES

CANDIDATE_TYPES: tuple[str, ...] = EMAIL_TYPES[:10]  # the ten editable types (J01)

TYPE_LABELS: dict[str, str] = {
    "otp_code": "Verification code",
    "application_received": "Application received",
    "interview_invitation": "Interview invitation",
    "interview_changed": "Interview changed",
    "interview_reminder": "Interview reminder",
    "documents_requested": "Documents requested",
    "documents_reupload": "Documents: please re-upload",
    "documents_reminder": "Documents reminder",
    "offer_letter": "Offer letter",
    "rejection": "Rejection",
    "staff_password_reset": "Password reset (staff)",
    "staff_new_device": "New sign-in (staff)",
    "staff_notification": "Notification (staff)",
}


@dataclass(frozen=True)
class MergeField:
    key: str
    label: str
    kind: str = "text"  # "text" or "list"
    item_keys: tuple[str, ...] = field(default_factory=tuple)  # for a list of small records


_COMMON = [
    MergeField("candidate_name", "Candidate's name"),
    MergeField("company_name", "Company name"),
    MergeField("job_title", "Job title"),
    MergeField("application_number", "Application number"),
    MergeField("status_link", "Link to the candidate's status page"),
    MergeField("sender_name", "Name of the sending mailbox (signature)"),
]
_OTP = [
    MergeField("company_name", "Company name"),
    MergeField("sender_name", "Name of the sending mailbox (signature)"),
]

_SPECIFIC: dict[str, list[MergeField]] = {
    "otp_code": [
        MergeField("code", "The 6-digit code"),
        MergeField("minutes", "Minutes it is valid"),
    ],
    "application_received": [],
    "interview_invitation": [
        MergeField("date_long", "Interview date"),
        MergeField("time", "Interview time"),
        MergeField("mode", "In person or Virtual"),
        MergeField("venue", "Venue (in person)"),
        MergeField("meeting_link", "Meeting link (virtual)"),
        MergeField("round_name", "Round name"),
        MergeField("confirm_link", "Link to confirm or say you cannot attend"),
    ],
    "interview_changed": [
        MergeField("change_kind", "rescheduled, postponed or cancelled"),
        MergeField("date_long", "New date"),
        MergeField("time", "New time"),
        MergeField("old_date_long", "Earlier date"),
        MergeField("old_time", "Earlier time"),
        MergeField("venue", "Venue"),
        MergeField("meeting_link", "Meeting link"),
    ],
    "interview_reminder": [
        MergeField("date_long", "Interview date"),
        MergeField("time", "Interview time"),
        MergeField("venue", "Venue"),
        MergeField("meeting_link", "Meeting link"),
        MergeField("kind", "evening_before or nudge"),
    ],
    "documents_requested": [
        MergeField("due_date_long", "Due date"),
        MergeField("items", "Documents asked for (one per line)", kind="list"),
    ],
    "documents_reupload": [
        MergeField("items", "Documents sent back", kind="list", item_keys=("label", "reason")),
    ],
    "documents_reminder": [MergeField("due_date_long", "Due date")],
    "offer_letter": [
        MergeField("reference_no", "Offer reference"),
        MergeField("accept_by_long", "Respond by"),
        MergeField("joining_date_long", "Proposed joining date"),
    ],
    "rejection": [],
}


def merge_fields(email_type: str) -> list[MergeField]:
    base = _OTP if email_type == "otp_code" else _COMMON
    return [*base, *_SPECIFIC[email_type]]


def allowed_keys(email_type: str) -> set[str]:
    return {f.key for f in merge_fields(email_type)}


def merge_fields_payload(email_type: str) -> list[dict]:
    return [
        {
            "key": f.key,
            "label": f.label,
            "kind": f.kind,
            **({"itemKeys": list(f.item_keys)} if f.item_keys else {}),
        }
        for f in merge_fields(email_type)
    ]


def sample_context(email_type: str, *, company_name: str, sender_name: str = "") -> dict:
    """Sample values for the preview and the test send. The links go nowhere on purpose."""
    base = settings.PUBLIC_URL.rstrip("/")
    values: dict = {
        "candidate_name": "Asha Verma",
        "company_name": company_name,
        "job_title": "Audit Associate",
        "application_number": "SAMPLE-AUD-2026-0001",
        "status_link": f"{base}/status/sample-link",
        "sender_name": sender_name or company_name,
        "code": "123456",
        "minutes": "10",
        "date_long": "30 Nov 2026",
        "time": "02:30 PM",
        "mode": "In person",
        "venue": "Head office, 2nd floor",
        "meeting_link": "https://meet.example.com/sample",
        "round_name": "Round 1",
        "confirm_link": f"{base}/status/sample-link",
        "change_kind": "rescheduled",
        "old_date_long": "28 Nov 2026",
        "old_time": "11:00 AM",
        "kind": "evening_before",
        "due_date_long": "7 Dec 2026",
        "reference_no": "SAMPLE/HR/OL/2026-27/0001",
        "accept_by_long": "10 Dec 2026",
        "joining_date_long": "4 Jan 2027",
    }
    if email_type == "documents_requested":
        values["items"] = ["Aadhaar card", "Latest payslip", "Degree certificate"]
    if email_type == "documents_reupload":
        values["items"] = [
            {"label": "Aadhaar card", "reason": "The photo was not clear."},
            {"label": "Degree certificate", "reason": "Page 2 is missing."},
        ]
    allowed = allowed_keys(email_type)
    return {k: v for k, v in values.items() if k in allowed}
