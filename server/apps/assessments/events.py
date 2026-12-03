"""Event labels of the test set (``assessments.*``). Document views and prints are core events."""

LABELS: dict[str, str] = {
    "assessments.assessment.created": "Created the test set",
    "assessments.assessment.updated": "Updated the test set",
    "assessments.assessment.versioned": (
        "Test set changed after scoring began: version {version_no} created ({reason})"
    ),
    "assessments.assessment.cloned": "Test set copied from another job",
    "assessments.file.added": "Added {kind_label} {label} to the test set",
    "assessments.file.removed": "Removed {kind_label} {label} from the test set",
}
