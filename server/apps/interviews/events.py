"""Event labels of interviews (CONTRACTS 4.8). Plain language for the history timeline."""

LABELS: dict[str, str] = {
    "interviews.interview.scheduled": "Scheduled an interview and emailed the invitation",
    "interviews.interview.bulk_scheduled": "Bulk schedule: {succeeded} done, {failed} failed",
    "interviews.interview.rescheduled": "Rescheduled the interview and emailed the candidate",
    "interviews.interview.postponed": "Postponed the interview: {reason}",
    "interviews.interview.cancelled": "Cancelled the interview: {reason}",
    "interviews.interview.response_set": "Recorded the candidate's answer by hand",
    "interviews.interview.candidate_responded": "The candidate answered the interview invitation",
    "interviews.interview.attendance_set": "Marked the candidate present or absent",
    "interviews.decision.recorded": "Recorded the panel decision",
    "interviews.salary.forwarded": "Forwarded the negotiated salary to the HR admin",
    "interviews.salary.refused": "A salary forward was refused (no figure kept)",
    "salary.viewed": "Opened the negotiated salary",
}
