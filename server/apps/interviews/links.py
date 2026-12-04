"""The candidate's status-page link for interview emails.

One implementation owns it: ``apps.candidates.status_links.status_link_for`` (U20) keeps an
encrypted copy of the token beside its hash and reuses it, so every email carries the same working
link. Routine emails never call ``issue_status_token`` (it would kill earlier links).
"""

from __future__ import annotations

from apps.candidates.status_links import status_link_for


def status_link(application) -> str:
    return status_link_for(application)


def confirm_link(application, interview_id) -> str:
    """The status page at the interview card (the card has ``id="interview-<id>"``)."""
    return f"{status_link(application)}#interview-{interview_id}"
