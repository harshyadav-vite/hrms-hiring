"""Event labels of the applications app (CONTRACTS 4.8). Plain language, no internal keys."""

LABELS: dict[str, str] = {
    "applications.application.submitted": "Application {number} submitted",
    "applications.application.stage_changed": "Moved to stage {stage}",
    "applications.other_applications.viewed": "Viewed the candidate's other applications",
    "applications.note.added": "Added an internal note",
    "applications.tag.added": "Added the tag {tag}",
    "applications.tag.removed": "Removed the tag {tag}",
    "applications.tag.renamed": "Renamed a tag",
    "applications.tag.merged": "Merged the tag {source} into {target}",
    "applications.tag.merged_into": "The tag {source} was merged into {target}",
    "applications.tag.deactivated": "Switched off a tag",
    "applications.tag.activated": "Switched on a tag",
    "applications.application.bulk_moved": "Bulk move: {succeeded} done, {failed} failed",
    "applications.application.bulk_rejected": "Bulk reject: {succeeded} done, {failed} failed",
    "applications.application.bulk_tagged": "Bulk tag: {succeeded} done, {failed} failed",
}
