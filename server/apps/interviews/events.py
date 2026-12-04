"""Event labels of interviews (CONTRACTS 4.8). Plain language for the history timeline."""

LABELS: dict[str, str] = {
    "interviews.interview.scheduled": "Scheduled an interview and emailed the invitation",
    "interviews.interview.bulk_scheduled": "Bulk schedule: {succeeded} done, {failed} failed",
    "interviews.interview.rescheduled": "Rescheduled the interview and emailed the candidate",
    "interviews.interview.postponed": "Postponed the interview: {reason}",
    "interviews.interview.cancelled": "Cancelled the interview: {reason}",
    "interviews.interview.response_set": "Recorded the candidate's answer by hand",
    "interviews.interview.candidate_responded": "The candidate answered the interview invitation",
}
