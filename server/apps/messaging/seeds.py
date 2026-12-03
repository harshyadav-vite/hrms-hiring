"""Fresh draft wording for the ten candidate email types (J01), written for this build.

Plain English, short, one idea per paragraph. Candidates are sent to their status page (the
``status_link`` merge field) rather than asked to reply. Dates arrive already written as
``30 Nov 2026`` and times as ``02:30 PM`` (IST) from the sending feature. No email carries salary.
The signature comes from the sending mailbox's name and the company name in settings
(``signature_html``). Only text and ``{{ name }}`` placeholders (``merge_fields``) are used: lists
and optional lines come from code-built fields such as ``items_html`` and ``where_html``.
Every company gets the same wording with its own name merged in; the HR admin edits it in the app.
"""

from __future__ import annotations

SIGNATURE = "<p>Regards,<br>{{ signature_html }}</p>"
_STATUS = '<a href="{{ status_link }}">{{ status_link }}</a>'
_HELLO = "<p>Dear {{ candidate_name }},</p>"

SEEDS: dict[str, tuple[str, str]] = {
    "otp_code": (
        "Your verification code for {{ company_name }}",  # the code stays out of the subject line
        "<p>Your verification code for {{ company_name }} is:</p>"
        "<p><strong>{{ code }}</strong></p>"
        "<p>It works for {{ minutes }} minutes. Please do not share it with anyone.</p>"
        "<p>If you did not ask for this code, you can ignore this email.</p>" + SIGNATURE,
    ),
    "application_received": (
        "We have received your application for {{ job_title }}",
        _HELLO + "<p>Thank you for applying for {{ job_title }} at {{ company_name }}. "
        "We have received your application.</p>"
        "<p>Your application number is <strong>{{ application_number }}</strong>.</p>"
        "<p>You can follow your application and see any next steps on your status page:</p>"
        f"<p>{_STATUS}</p>"
        "<p>Please keep this email. The link is personal to you.</p>" + SIGNATURE,
    ),
    "interview_invitation": (
        "Interview invitation: {{ job_title }} on {{ date_long }}",
        _HELLO + "<p>We would like to invite you to {{ round_name }} for {{ job_title }} at "
        "{{ company_name }}.</p>"
        "<p><strong>Date:</strong> {{ date_long }}<br>"
        "<strong>Time:</strong> {{ time }} (IST)<br>"
        "<strong>Mode:</strong> {{ mode }}{{ where_html }}</p>"
        "<p>Please tell us whether you can attend. Open this link and choose Confirm or "
        "Cannot attend:</p>"
        '<p><a href="{{ confirm_link }}">{{ confirm_link }}</a></p>'
        f"<p>You can also see these details on your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "interview_changed": (
        "Your interview for {{ job_title }} has been {{ change_kind }}",
        _HELLO + "<p>Your interview for {{ job_title }} at {{ company_name }} has been "
        "{{ change_kind }}.</p>{{ details_html }}"
        f"<p>Please check your status page for the latest details: {_STATUS}</p>" + SIGNATURE,
    ),
    "interview_reminder": (
        "{{ reminder_subject }}",
        _HELLO + f"{{{{ reminder_intro_html }}}}<p>Your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "documents_requested": (
        "Documents needed for {{ job_title }} by {{ due_date_long }}",
        _HELLO + "<p>To go ahead with your application for {{ job_title }} at {{ company_name }}, "
        "please upload these documents by <strong>{{ due_date_long }}</strong>:</p>"
        "{{ items_html }}"
        f"<p>Upload them on your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "documents_reupload": (
        "Please upload some documents again for {{ job_title }}",
        _HELLO + "<p>We could not accept the following documents for {{ job_title }}:</p>"
        "{{ items_html }}"
        f"<p>Please upload them again on your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "documents_reminder": (
        "Reminder: documents due on {{ due_date_long }}",
        _HELLO
        + "<p>This is a reminder that your documents for {{ job_title }} at {{ company_name }} "
        "are due on <strong>{{ due_date_long }}</strong>.</p>"
        f"<p>You can upload them on your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "offer_letter": (
        "Your offer letter from {{ company_name }}: {{ job_title }}",
        _HELLO + "<p>We are pleased to offer you the position of {{ job_title }} at "
        "{{ company_name }}. Your offer letter (reference {{ reference_no }}) is attached to "
        "this email.</p>"
        "<p>Please read it and respond by <strong>{{ accept_by_long }}</strong>. "
        "The proposed joining date is {{ joining_date_long }}.</p>"
        f"<p>You can accept or decline on your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "rejection": (
        "Your application for {{ job_title }}",
        _HELLO
        + "<p>Thank you for your interest in {{ job_title }} at {{ company_name }} and for the "
        "time you gave to the process.</p>"
        "<p>After careful thought, we will not be taking your application further at this time.</p>"
        "<p>We wish you every success ahead.</p>"
        f"<p>Your status page: {_STATUS}</p>" + SIGNATURE,
    ),
}
