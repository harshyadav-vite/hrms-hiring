"""Event labels of document checklists (``documents.<thing>.<action>``)."""

LABELS: dict[str, str] = {
    "documents.checklist.saved": "Saved the document checklist (version {version_no})",
    "documents.checklist.cloned": "Copied the document checklist from another job post",
    "documents.checklisttemplate.created": "Saved checklist template {name}",
    "documents.checklisttemplate.updated": "Changed a checklist template",
    "documents.checklisttemplate.deleted": "Deleted checklist template {name}",
}
