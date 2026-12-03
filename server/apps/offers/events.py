"""Event labels of offer templates (``offers.*``). Letter events are added by U27."""

LABELS: dict[str, str] = {
    "offers.template.uploaded": "Uploaded offer letter template {name} (version {version})",
    "offers.template.rejected": "Offer letter template {filename} was refused ({code})",
    "offers.template.checked": "Re-checked offer letter template {name} version {version}",
    "offers.template.previewed": "Previewed offer letter template {name} version {version}",
    "offers.job_template.set": "Offer letter template for the job set to {name}",
}
