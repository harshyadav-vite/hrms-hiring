"""Event labels of the job state machine (``jobs.job.<action>``)."""

LABELS: dict[str, str] = {
    "jobs.job.submitted": "Submitted the job post for review",
    "jobs.job.approved": "Approved the job post",
    "jobs.job.sent_back": "Sent the job post back to the author: {comment}",
    "jobs.job.auto_returned": "Job post returned to review after an edit: {comment}",
    "jobs.job.published": "Published the job post",
    "jobs.job.paused": "Paused the job post",
    "jobs.job.closed": "Closed the job post",
    "jobs.job.reopened": "Reopened the job post",
    "jobs.job.archived": "Archived the job post",
}
