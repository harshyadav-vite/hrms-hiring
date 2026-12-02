"""Event labels of the job state machine (``jobs.job.<action>``)."""

LABELS: dict[str, str] = {
    "jobs.job.created": "Created the job post for requisition {requisition_number}",
    "jobs.job.updated": "Edited the job post details",
    "jobs.job.panel_changed": "Changed the panel, score scale or rounds",
    "jobs.job.settings_changed": "Changed the job post settings",
    "jobs.job.cloned": "Cloned the job post {source_title}",
    "jobs.job.bulk_closed": "Closed several job posts",
    "jobs.job.bulk_paused": "Paused several job posts",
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
