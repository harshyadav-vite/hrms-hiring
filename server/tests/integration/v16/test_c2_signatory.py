"""Signatory snapshot over HTTP (U58, v1.6 item 9d; SEC-V16-02).

A preview, a release and a revise store the signatory's name and title as text. A later master edit
never changes a released letter. Another company's signatory, or a switched-off one, is refused
with a 400 on ``signatoryId``.
"""

from __future__ import annotations

import pytest

from apps.offers.models import OfferLetter, OfferPreview
from tests.integration.v16.helpers import offer_ready, ok
from tests.integration.w4.helpers import build_world, preview, release

pytestmark = pytest.mark.django_db


def _signatory(api, user, company, name="Meera Iyer", title="HR Head"):
    return str(
        ok(
            api(user).post(
                f"/api/v1/c/{company.slug}/masters/signatories",
                {"name": name, "title": title},
                format="json",
            ),
            201,
        )["id"]
    )


def _rename(api, user, company, sig_id, name, title):
    return api(user).patch(
        f"/api/v1/c/{company.slug}/masters/signatories/{sig_id}",
        {"name": name, "title": title},
        format="json",
    )


def test_signatory_is_snapshot_on_preview_release_and_revise(company, hr_admin, api):
    w = build_world(company)
    offer_ready(api, w)
    sig = _signatory(api, hr_admin, company)

    pv = ok(preview(api, w, signatoryId=sig), 201)
    first = OfferPreview.objects.get(pk=pv["previewId"])
    assert first.inputs["letter"]["signatory_name"] == "Meera Iyer"
    assert first.inputs["letter"]["signatory_title"] == "HR Head"
    assert first.inputs["letter"]["signatory_id"] == sig

    renamed = _rename(api, hr_admin, company, sig, "Meera I. Iyer", "Director HR")
    assert renamed.status_code == 200, renamed.content
    ok(release(api, w, pv["previewId"]), 201)
    first.refresh_from_db()
    assert first.inputs["letter"]["signatory_name"] == "Meera Iyer", (
        "a released letter keeps its signatory"
    )

    # a revise previews again: the new snapshot carries the renamed master
    pv2 = ok(preview(api, w, signatoryId=sig), 201)
    second = OfferPreview.objects.get(pk=pv2["previewId"])
    assert second.inputs["letter"]["signatory_name"] == "Meera I. Iyer"
    assert second.inputs["letter"]["signatory_title"] == "Director HR"
    released = OfferLetter.objects.get(application=w.a, state="released")
    revised = api(w.hm).post(
        f"/api/v1/c/{company.slug}/offer-letters/{released.pk}/revise",
        {"previewId": pv2["previewId"], "reason": "Signatory title corrected"},
        format="json",
    )
    assert revised.status_code in (200, 201), revised.content
    third = OfferPreview.objects.get(pk=pv2["previewId"])
    assert third.inputs["letter"]["signatory_name"] == "Meera I. Iyer"
    assert OfferLetter.objects.filter(application=w.a, state="released").count() == 1


def test_another_companys_signatory_is_refused(company, other_company, hr_admin, outsider, api):
    w = build_world(company)
    offer_ready(api, w)
    foreign = _signatory(api, outsider, other_company, name="Other Signer", title="Other")
    resp = preview(api, w, signatoryId=foreign)
    assert resp.status_code == 400
    assert "signatoryId" in resp.json()["fieldErrors"]
    assert "Other Signer" not in resp.content.decode()


def test_a_switched_off_signatory_is_refused(company, hr_admin, api):
    w = build_world(company)
    offer_ready(api, w)
    sig = _signatory(api, hr_admin, company)
    off = api(hr_admin).post(
        f"/api/v1/c/{company.slug}/masters/signatories/{sig}/deactivate",
        {"reason": "Left the company"},
        format="json",
    )
    assert off.status_code == 200, off.content
    resp = preview(api, w, signatoryId=sig)
    assert resp.status_code == 400
    assert "signatoryId" in resp.json()["fieldErrors"]
