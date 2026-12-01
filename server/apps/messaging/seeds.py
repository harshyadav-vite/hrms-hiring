"""Fresh draft wording for the ten candidate email types (J01), written for this build.

Plain English, short, one idea per paragraph. Candidates are sent to their status page (the
``status_link`` merge field) rather than asked to reply. Dates arrive already written as
``30 Nov 2026`` and times as ``02:30 PM`` (IST) from the sending feature. No email carries salary.
The signature comes from the sending mailbox's name and the company name in settings.
Every company gets the same wording with its own name merged in; the HR admin edits it in the app.
"""

from __future__ import annotations

SIGNATURE = (
    "<p>Regards,<br>"
    "{% if sender_name and sender_name != company_name %}{{ sender_name }}<br>{% endif %}"
    "{{ company_name }}</p>"
)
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
        "<strong>Mode:</strong> {{ mode }}"
        "{% if venue %}<br><strong>Venue:</strong> {{ venue }}{% endif %}"
        "{% if meeting_link %}<br><strong>Meeting link:</strong> "
        '<a href="{{ meeting_link }}">{{ meeting_link }}</a>{% endif %}</p>'
        "<p>Please tell us whether you can attend. Open this link and choose Confirm or "
        "Cannot attend:</p>"
        '<p><a href="{{ confirm_link }}">{{ confirm_link }}</a></p>'
        f"<p>You can also see these details on your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "interview_changed": (
        "Your interview for {{ job_title }} has been {{ change_kind }}",
        _HELLO + "<p>Your interview for {{ job_title }} at {{ company_name }} has been "
        "{{ change_kind }}.</p>"
        "{% if change_kind == 'cancelled' %}"
        "<p>It was planned for {{ old_date_long }} at {{ old_time }} (IST). "
        "We will contact you if a new interview is arranged.</p>"
        "{% else %}"
        "<p><strong>New date:</strong> {{ date_long }}<br>"
        "<strong>New time:</strong> {{ time }} (IST)"
        "{% if venue %}<br><strong>Venue:</strong> {{ venue }}{% endif %}"
        "{% if meeting_link %}<br><strong>Meeting link:</strong> "
        '<a href="{{ meeting_link }}">{{ meeting_link }}</a>{% endif %}</p>'
        "<p>It was earlier planned for {{ old_date_long }} at {{ old_time }} (IST).</p>"
        "{% endif %}"
        f"<p>Please check your status page for the latest details: {_STATUS}</p>" + SIGNATURE,
    ),
    "interview_reminder": (
        "{% if kind == 'nudge' %}Please confirm your interview for {{ job_title }}"
        "{% else %}Reminder: your interview for {{ job_title }} is on {{ date_long }}{% endif %}",
        _HELLO + "{% if kind == 'nudge' %}"
        "<p>We have not yet heard whether you can attend your interview for {{ job_title }} on "
        "{{ date_long }} at {{ time }} (IST).</p>"
        "<p>Please open your status page and choose Confirm or Cannot attend:</p>"
        "{% else %}"
        "<p>This is a reminder about your interview for {{ job_title }} at {{ company_name }}.</p>"
        "{% endif %}"
        "<p><strong>Date:</strong> {{ date_long }}<br>"
        "<strong>Time:</strong> {{ time }} (IST)"
        "{% if venue %}<br><strong>Venue:</strong> {{ venue }}{% endif %}"
        "{% if meeting_link %}<br><strong>Meeting link:</strong> "
        '<a href="{{ meeting_link }}">{{ meeting_link }}</a>{% endif %}</p>'
        f"<p>Your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "documents_requested": (
        "Documents needed for {{ job_title }} by {{ due_date_long }}",
        _HELLO + "<p>To go ahead with your application for {{ job_title }} at {{ company_name }}, "
        "please upload these documents by <strong>{{ due_date_long }}</strong>:</p>"
        "<ul>{% for item in items %}<li>{{ item }}</li>{% endfor %}</ul>"
        f"<p>Upload them on your status page: {_STATUS}</p>" + SIGNATURE,
    ),
    "documents_reupload": (
        "Please upload some documents again for {{ job_title }}",
        _HELLO + "<p>We could not accept the following documents for {{ job_title }}:</p>"
        "<ul>{% for item in items %}<li><strong>{{ item.label }}</strong>: "
        "{{ item.reason }}</li>{% endfor %}</ul>"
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
