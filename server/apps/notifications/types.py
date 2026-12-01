"""Notification types (CONTRACTS section 4.17) and the labels shown on the preferences screen."""

NOTIFICATION_LABELS: dict[str, str] = {
    "requisition.awaiting_approval": "A requisition is waiting for your approval",
    "requisition.decided": "Your requisition was approved or returned",
    "job.awaiting_review": "A job post is waiting for your review",
    "job.review_decided": "Your job post was approved or sent back",
    "interview.declined": "A candidate declined an interview",
    "documents.submitted": "A candidate submitted documents",
    "offer.accepted": "A candidate accepted an offer",
    "offer.declined": "A candidate declined an offer",
    "salary.forwarded": "Negotiated salary was forwarded",
    "job.openings_filled": "All openings of a job are filled",
    "export.ready": "Your export is ready to download",
    "import.done": "Your import has finished",
    "ops.job_failed": "A background job failed",
    "blacklist.open_applications": "A blacklisted person has open applications",
}
NOTIFICATION_TYPES = frozenset(NOTIFICATION_LABELS)
