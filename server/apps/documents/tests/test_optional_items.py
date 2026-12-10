"""A request's completion with optional items (BUG-U33-06, AS-249).

Complete = every required item verified AND every optional item the candidate supplied verified.
An optional item left empty never blocks. An all-optional request may be submitted empty and is
then verified at once.
"""

import pytest

from apps.documents import common, selectors
from apps.documents.models import DocumentRequest
from apps.documents.tests.conftest import BASE, PDF, item, upload
from apps.documents.tests.test_candidate import section, sub_of
from apps.documents.tests.test_review import state_of, verify
from core.models import Event

pytestmark = pytest.mark.django_db


def optional_checklist() -> dict:
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [
            {
                "id": "sextras",
                "title": "Extras",
                "items": [
                    item("qpassport", "file", "Passport", required=False, accept=["pdf"]),
                    item("qnotice", "short_text", "Notice period", required=False),
                ],
            }
        ],
    }


@pytest.fixture
def optional_only(w, api, anon_api, requested_factory):
    return requested_factory(optional_checklist())


@pytest.fixture
def requested_factory(w, api, anon_api):
    from types import SimpleNamespace

    from apps.applications.kernel import rotate_status_token
    from apps.candidates import access

    def make(schema):
        w.p.checklist.schema = schema
        w.p.checklist.save()
        resp = api(w.hm).post(
            f"{BASE}/applications/{w.app.pk}/document-requests",
            {"senderId": str(w.sender.pk)},
            format="json",
        )
        assert resp.status_code == 201, resp.content
        token = rotate_status_token(w.app)
        anon_api.cookies[access.DEVICE_COOKIE] = access.issue_device(w.app.candidate.email_hash)
        return SimpleNamespace(
            w=w,
            client=anon_api,
            token=token,
            base=f"/api/v1/public/applications/{token}",
            doc_request=DocumentRequest.objects.get(application=w.app),
        )

    return make


def submit(r):
    return r.client.post(f"{r.base}/documents/submit", {}, format="json")


# --- the rule itself -------------------------------------------------------------------------


def test_is_complete_rule():
    schema = {
        "sections": [
            {
                "items": [
                    {"id": "qreq", "required": True},
                    {"id": "qopt", "required": False},
                ]
            }
        ]
    }
    assert not common.is_complete(schema, {"qreq": "uploaded", "qopt": "waiting"})
    assert common.is_complete(schema, {"qreq": "verified", "qopt": "waiting"})
    assert common.is_complete(schema, {"qreq": "verified", "qopt": "verified"})
    assert not common.is_complete(schema, {"qreq": "verified", "qopt": "uploaded"})
    assert not common.is_complete(schema, {"qreq": "verified", "qopt": "needs_reupload"})
    assert not common.is_complete({"sections": []}, {})


# --- all optional, with uploads ----------------------------------------------------------------


def test_all_optional_with_uploads_completes_when_every_uploaded_item_is_verified(
    optional_only, api
):
    r = optional_only
    assert upload(r.client, r.base, "qpassport", PDF, "pp.pdf").status_code == 201
    assert section(r)["canSubmit"] is True
    assert submit(r).status_code == 200
    assert state_of(r) == "submitted"  # an uploaded item waits for staff
    assert not selectors.request_is_verified(r.w.app.pk)

    resp = verify(api(r.w.hm), r, "qpassport")
    assert resp.status_code == 200
    assert state_of(r) == "verified"  # qnotice stayed empty and does not block
    assert sub_of(r, "qnotice").state == "waiting"
    assert selectors.request_is_verified(r.w.app.pk)
    assert Event.objects.filter(event_type="documents.request.verified").count() == 1


def test_all_optional_with_two_uploads_needs_both_verified(optional_only, api):
    r = optional_only
    upload(r.client, r.base, "qpassport", PDF, "pp.pdf")
    saved = r.client.post(
        f"{r.base}/documents/items/qnotice/value", {"value": "30 days"}, format="json"
    )
    assert saved.status_code == 200
    assert submit(r).status_code == 200
    verify(api(r.w.hm), r, "qpassport")
    assert state_of(r) == "submitted"
    verify(api(r.w.hm), r, "qnotice")
    assert state_of(r) == "verified"


# --- all optional, nothing uploaded ------------------------------------------------------------


def test_all_optional_empty_submit_is_verified_at_once_and_opens_the_offer_gate(optional_only):
    from apps.offers.letters import documents_verified

    r = optional_only
    assert section(r)["canSubmit"] is True
    assert not documents_verified(r.w.app.pk)
    resp = submit(r)
    assert resp.status_code == 200, resp.content
    assert resp.json()["state"] == "verified"
    assert state_of(r) == "verified" and r.doc_request.verified_at is not None
    assert selectors.request_is_verified(r.w.app.pk)
    assert documents_verified(r.w.app.pk)
    events = list(
        Event.objects.filter(event_type__startswith="documents.request.").values_list(
            "event_type", flat=True
        )
    )
    assert "documents.request.submitted" in events and "documents.request.verified" in events
    # runs twice: the second submit is refused and adds no event
    again = submit(r)
    assert again.status_code == 409
    assert Event.objects.filter(event_type="documents.request.verified").count() == 1


# --- mixed -------------------------------------------------------------------------------------


def mixed_checklist() -> dict:
    schema = optional_checklist()
    schema["sections"][0]["items"].insert(0, item("qpancard", "file", "PAN card", accept=["pdf"]))
    return schema


def test_mixed_required_verified_with_optional_left_empty_completes(requested_factory, api):
    r = requested_factory(mixed_checklist())
    assert section(r)["canSubmit"] is False  # the required PAN card is missing
    upload(r.client, r.base, "qpancard", PDF, "pan.pdf")
    assert submit(r).status_code == 200
    assert state_of(r) == "submitted"  # a required item is still to be reviewed
    verify(api(r.w.hm), r, "qpancard")
    assert state_of(r) == "verified"


def test_mixed_supplied_optional_item_must_be_verified_too(requested_factory, api):
    r = requested_factory(mixed_checklist())
    upload(r.client, r.base, "qpancard", PDF, "pan.pdf")
    upload(r.client, r.base, "qpassport", PDF, "pp.pdf")
    assert submit(r).status_code == 200
    verify(api(r.w.hm), r, "qpancard")
    assert state_of(r) == "submitted"  # the uploaded passport is still unchecked
    verify(api(r.w.hm), r, "qpassport")
    assert state_of(r) == "verified"


def test_mixed_empty_submit_still_needs_the_required_item(requested_factory):
    r = requested_factory(mixed_checklist())
    resp = submit(r)
    assert resp.status_code == 400
    assert set(resp.json()["fieldErrors"]) == {"qpancard"}
    assert state_of(r) == "sent"
