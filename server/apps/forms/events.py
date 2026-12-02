"""Event labels of forms (``forms.<thing>.<action>``)."""

LABELS: dict[str, str] = {
    "forms.form.created": "Started the application form",
    "forms.form.draft_saved": "Saved the application form draft ({questions} questions)",
    "forms.form.draft_from_template": "Started the application form draft from a template",
    "forms.form.published": "Published application form version {version_no}",
    "forms.formtemplate.created": "Saved form template {name}",
    "forms.job.cloned": "Copied the application form draft from another job post",
}
