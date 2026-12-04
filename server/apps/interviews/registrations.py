"""Hooks into core registries (CONTRACTS 4.23). Imported by ``InterviewsConfig.ready``.

* ``status_sections``: the ``interviews`` section of the candidate status page (order 10).
* ``applicant_summary_fields``: ``nextInterview`` on the applicant detail.
"""

from __future__ import annotations

from apps.interviews import selectors
from core import registries

registries.status_sections.register(
    "interviews", selectors.public_interviews_section, order=10, fields=("items",)
)
registries.applicant_summary_fields.register("nextInterview", selectors.next_interview_summary)
