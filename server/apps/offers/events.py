"""Event labels of the offers app (``offers.*``): templates (U14), letters and the hiring record
(U27). Payloads never hold salary."""

LABELS: dict[str, str] = {
    "offers.template.uploaded": "Uploaded offer letter template {name} (version {version})",
    "offers.template.rejected": "Offer letter template {filename} was refused ({code})",
    "offers.template.checked": "Re-checked offer letter template {name} version {version}",
    "offers.template.previewed": "Previewed offer letter template {name} version {version}",
    "offers.job_template.set": "Offer letter template for the job set to {name}",
    "offers.letter.previewed": "Previewed an offer letter",
    "offers.letter.released": "Released offer letter {reference_no}",
    "offers.letter.revised": "Revised the offer letter (superseded by a new letter)",
    "offers.letter.withdrawn": "Withdrew offer letter {reference_no}",
    "offers.letter.accepted": "The candidate accepted offer letter {reference_no}",
    "offers.letter.declined": "The candidate declined offer letter {reference_no}",
    "offers.letter.viewed": "The candidate opened the offer letter",
    "offers.hiring_record.generated": "Hiring record made",
    "offers.hiring_record.viewed": "Hiring record viewed",
}
