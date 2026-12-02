"""Event labels of the requisition workflow (``requisitions.requisition.<verb>``)."""

LABELS: dict[str, str] = {
    "requisitions.requisition.created": "Raised a requisition draft for {role_title}",
    "requisitions.requisition.updated": "Edited the requisition",
    "requisitions.requisition.submitted": "Submitted requisition {number} for approval",
    "requisitions.requisition.approved": "Approved requisition {number}",
    "requisitions.requisition.returned": "Returned requisition {number}: {comment}",
    "requisitions.requisition.closed": "Closed requisition {number}",
    "requisitions.requisition.sod_overridden": (
        "Technical admin overrode separation of duties on {decision} of the requisition"
    ),
    "requisitions.requisition.bulk_approved": "Approved requisitions in bulk",
    "requisitions.requisition.bulk_returned": "Returned requisitions in bulk",
}
