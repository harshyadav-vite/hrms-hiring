"""Reason lists over HTTP (U58, v1.6 item 9b; SEC-V16-04).

* The offer withdraw text is a snapshot: renaming the master label afterwards does not change the
  text stored on the released letter.
* The public status payload carries ``reasonOptions`` for the three candidate-facing categories,
  active labels only: no ids, no staff-only category, no switched-off label, no other company's
  labels.
"""

from __future__ import annotations

import pytest

from apps.masters.models import ReasonOption
from apps.offers.models import OfferLetter
from tests.integration.v16.helpers import offer_ready, ok
from tests.integration.w4.helpers import (
    build_world,
    candidate_browser,
    candidate_public,
    candidate_token,
    preview,
    release,
    withdraw,
)

pytestmark = pytest.mark.django_db


def _reason(api, hr, company, category: str, label: str, *, active: bool = True) -> str:
    body = {"label": label, "category": category}
    rid = str(
        ok(api(hr).post(f"/api/v1/c/{company.slug}/masters/reasons", body, format="json"), 201)[
            "id"
        ]
    )
    if not active:
        ok(
            api(hr).post(
                f"/api/v1/c/{company.slug}/masters/reasons/{rid}/deactivate",
                {"reason": "No longer used by the team"},
                format="json",
            )
        )
    return rid


def test_offer_withdraw_text_is_a_snapshot_after_the_master_label_is_renamed(
    company, hr_admin, api
):
    w = build_world(company)
    offer_ready(api, w)
    pv = ok(preview(api, w), 201)
    ok(release(api, w, pv["previewId"]), 201)
    letter_id = str(OfferLetter.objects.get(application=w.a, state="released").pk)

    rid = _reason(api, hr_admin, company, "offer_withdraw", "Role put on hold")
    ok(withdraw(api, w, letter_id, reason="Role put on hold"))
    stored = OfferLetter.objects.get(pk=letter_id)
    assert stored.withdraw_reason == "Role put on hold"

    renamed = api(hr_admin).patch(
        f"/api/v1/c/{company.slug}/masters/reasons/{rid}",
        {"label": "Hiring paused by management"},
        format="json",
    )
    assert renamed.status_code == 200, renamed.content
    assert ReasonOption.objects.get(pk=rid).label == "Hiring paused by management"
    stored.refresh_from_db()
    assert stored.withdraw_reason == "Role put on hold", "a released withdraw text never changes"


def test_public_reason_options_hold_only_active_candidate_categories(
    company, other_company, hr_admin, outsider, api
):
    w = build_world(company)
    _reason(api, hr_admin, company, "candidate_withdraw", "Found another role")
    _reason(api, hr_admin, company, "candidate_withdraw", "Switched off reason", active=False)
    _reason(api, hr_admin, company, "offer_decline", "Salary is lower than expected")
    _reason(api, hr_admin, company, "interview_cant_attend", "Travel problem")
    _reason(api, hr_admin, company, "offer_withdraw", "STAFF ONLY withdraw label")
    _reason(api, hr_admin, company, "interview_postpone", "STAFF ONLY postpone label")
    # another company's active candidate label must not leak either
    ok(
        api(outsider).post(
            f"/api/v1/c/{other_company.slug}/masters/reasons",
            {"label": "OTHER COMPANY label", "category": "candidate_withdraw"},
            format="json",
        ),
        201,
    )

    token = candidate_token(w.a)
    browser = candidate_browser(w.a, token)  # the trusted device of the candidate
    payload = ok(browser.get(candidate_public(token)))
    options = payload["reasonOptions"]
    assert set(options) == {"offerDecline", "candidateWithdraw", "interviewCantAttend"}
    assert options["candidateWithdraw"] == ["Found another role"]
    assert options["offerDecline"] == ["Salary is lower than expected"]
    assert options["interviewCantAttend"] == ["Travel problem"]
    text = repr(payload)
    for banned in ("STAFF ONLY", "Switched off", "OTHER COMPANY"):
        assert banned not in text
    for entries in options.values():
        for entry in entries:
            assert isinstance(entry, str), "active labels only: no ids, no other fields"
