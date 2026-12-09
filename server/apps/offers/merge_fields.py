"""The merge fields an offer letter template may use (plan "Offer letter templates").

There is **no salary field**, and there never will be: pay is not in the letter (I04).
"""

from __future__ import annotations

import datetime as dt

from core.formatting import fmt_date_long

MERGE_FIELDS: tuple[str, ...] = (
    "candidate_name",
    "designation",
    "department",
    "location",
    "company_name",
    "company_address",
    "joining_date",
    "accept_by",
    "offer_date",
    "reference_no",
    "signatory_name",
    "signatory_title",
)
ALLOWED = frozenset(MERGE_FIELDS)

# What each field means, for the screens' "fields you can use" help.
DESCRIPTIONS: dict[str, str] = {
    "candidate_name": "The candidate's full name",
    "designation": "The job title offered",
    "department": "The department",
    "location": "The place of work",
    "company_name": "The company's name",
    "company_address": "The company's address",
    "joining_date": "The date of joining (30 Nov 2026)",
    "accept_by": "The last date to accept (30 Nov 2026)",
    "offer_date": "The date of the letter (30 Nov 2026)",
    "reference_no": "The letter's reference number",
    "signatory_name": "Who signs the letter",
    "signatory_title": "The signatory's title",
}

assert set(DESCRIPTIONS) == ALLOWED and len(MERGE_FIELDS) == 12


def sample_context(company, *, today: dt.date) -> dict[str, str]:
    """Sample values for a preview. Plainly fake so a preview is never mistaken for a letter."""
    return {
        "candidate_name": "Sample Candidate",
        "designation": "Audit Associate",
        "department": "Audit",
        "location": "Mumbai",
        "company_name": company.name,
        "company_address": (company.address or "Company address").replace("\n", ", "),
        "joining_date": fmt_date_long(today + dt.timedelta(days=30)),
        "accept_by": fmt_date_long(today + dt.timedelta(days=7)),
        "offer_date": fmt_date_long(today),
        "reference_no": f"{company.code}/HR/OL/SAMPLE/0000",
        "signatory_name": "Authorised Signatory",
        "signatory_title": "Partner",
    }
