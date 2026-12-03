"""Review fixes (U22 C5): closed applications, removed files, lock order, bulk caps."""

import pytest
from django.utils import timezone

from apps.applications.models import Application
from apps.documents.models import DocumentRequest
from apps.documents.tests.conftest import BASE, PDF, upload
from apps.documents.tests.test_candidate import fill_everything, sub_of
from apps.documents.tests.test_review import return_request, send_back, verify
from core.models import Document
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db


def close(app, how="rejected"):
    if how == "rejected":
        Application.objects.filter(pk=app.pk).update(
            is_open=False, stage="rejected", stage_before_rejection="documents"
        )
    else:
        Application.objects.filter(pk=app.pk).update(
            is_open=False, stage="withdrawn", withdrawn_at=timezone.now()
        )


# --- M1: a closed application is closed for documents ---------------------------------------------


@pytest.mark.parametrize("how", ["rejected", "withdrawn"])
def test_a_closed_application_refuses_every_candidate_write(requested, how):
    from apps.notifications.models import Notification

    base, client = requested.base, requested.client
    fill_everything(requested)
    doc_id = sub_of(requested, "qpancard").documents.get().pk
    close(requested.w.app, how)
    assert_problem(upload(client, base, "qdegree", PDF, "d.pdf"), 409, "STATE_NOT_ALLOWED")
    assert_problem(
        client.post(f"{base}/documents/items/qnotice/answer", {"value": "x"}, format="json"),
        409,
        "STATE_NOT_ALLOWED",
    )
    assert_problem(
        client.post(
            f"{base}/documents/items/qpancard/remove-file",
            {"documentId": str(doc_id)},
            format="json",
        ),
        409,
        "STATE_NOT_ALLOWED",
    )
    resp = client.post(f"{base}/documents/submit", {}, format="json")
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert not Notification.objects.filter(type="documents.submitted").exists()
    assert sub_of(requested, "qpancard").documents.count() == 1
    assert Document.objects.get(pk=doc_id).status == "active"


def test_a_closed_application_refuses_staff_review(requested, api):
    fill_everything(requested)
    requested.client.post(f"{requested.base}/documents/submit", {}, format="json")
    hm = api(requested.w.hm)
    send_back(hm, requested, "qpancard")
    close(requested.w.app)
    assert_problem(verify(hm, requested, "qdegree"), 409, "STATE_NOT_ALLOWED")
    assert_problem(send_back(hm, requested, "qdegree"), 409, "STATE_NOT_ALLOWED")
    assert_problem(return_request(hm, requested), 409, "STATE_NOT_ALLOWED")
    assert sub_of(requested, "qdegree").state == "uploaded"
    requested.doc_request.refresh_from_db()
    assert requested.doc_request.state == "submitted"


@pytest.mark.parametrize("how", ["rejected", "withdrawn"])
def test_cancel_works_on_a_closed_application_and_a_new_request_follows_a_restore(
    requested, api, how
):
    w = requested.w
    close(w.app, how)
    path = f"{BASE}/document-requests/{requested.doc_request.pk}/cancel"
    resp = api(w.hr).post(path, {"reason": "Application closed"}, format="json")
    assert resp.status_code == 200 and resp.json()["state"] == "cancelled"
    app = Application.objects.get(pk=w.app.pk)
    assert app.stage == how and app.is_open is False  # nothing was moved
    if how == "rejected":
        # a restore must land where a new request is possible
        assert app.stage_before_rejection == "interview"
    assert_problem(api(w.hr).post(path, {"reason": "x"}, format="json"), 409, "STATE_NOT_ALLOWED")
    # the one-open index no longer blocks: after a restore a new request can be made
    Application.objects.filter(pk=w.app.pk).update(
        is_open=True, stage="interview", stage_before_rejection="", withdrawn_at=None
    )
    new = api(w.hm).post(
        f"{BASE}/applications/{w.app.pk}/document-requests",
        {"senderId": str(w.sender.pk)},
        format="json",
    )
    assert new.status_code == 201
    assert DocumentRequest.objects.filter(application=w.app).count() == 2


# --- M2 / L4: a removed file disappears for everyone -----------------------------------------------


def test_a_removed_file_is_out_of_use_and_invisible_to_staff(requested, api):
    w = requested.w
    base, client = requested.base, requested.client
    doc_id = upload(client, base, "qpancard", PDF, "pan.pdf").json()["answers"]["qpancard"][0][
        "documentId"
    ]
    assert api(w.hm).get(f"{BASE}/documents/{doc_id}/view").status_code == 200
    remove = f"{base}/documents/items/qpancard/remove-file"
    assert client.post(remove, {"documentId": doc_id}, format="json").status_code == 200
    stored = Document.objects.get(pk=doc_id)  # kept for the record, out of use
    assert stored.status == "inactive" and stored.deactivated_at is not None
    for user in (w.hr, w.hm, w.recruiter, w.panel):
        assert api(user).get(f"{BASE}/documents/{doc_id}/view").status_code == 404, user.email
        assert api(user).get(f"{BASE}/documents/{doc_id}/download").status_code == 404
    # even if the row were active again, it is no longer on its item: the provider says no
    Document.objects.filter(pk=doc_id).update(status="active", deactivated_at=None)
    for user in (w.hr, w.hm, w.panel):
        assert api(user).get(f"{BASE}/documents/{doc_id}/view").status_code == 403
    # an inactive file cannot be removed again
    Document.objects.filter(pk=doc_id).update(status="inactive")
    assert client.post(remove, {"documentId": doc_id}, format="json").status_code == 404


# --- L2: the file is stored before the lock, and an unattached file is taken out of use ------------


def test_the_file_is_stored_before_the_application_is_locked(requested, monkeypatch):
    from apps.documents import candidate_service

    order: list[str] = []
    real_put, real_lock = candidate_service.storage.put_file, candidate_service.lock_application

    def put(**kw):
        order.append("store")
        return real_put(**kw)

    def lock(pk):
        order.append("lock")
        return real_lock(pk)

    monkeypatch.setattr(candidate_service.storage, "put_file", put)
    monkeypatch.setattr(candidate_service, "lock_application", lock)
    assert upload(requested.client, requested.base, "qpancard", PDF, "a.pdf").status_code == 201
    assert order == ["store", "lock"]


def test_a_file_that_cannot_be_attached_is_taken_out_of_use(requested):
    base, client = requested.base, requested.client
    assert upload(client, base, "qpancard", PDF, "a.pdf").status_code == 201
    assert_problem(upload(client, base, "qpancard", PDF, "b.pdf"), 400, "FILE_TOO_MANY")
    docs = Document.objects.filter(kind="checklist")
    assert docs.count() == 2 and docs.filter(status="active").count() == 1
    assert sub_of(requested, "qpancard").documents.count() == 1
    assert docs.filter(status="inactive").get().owner_id is None  # never owned by an item


# --- L3: bulk caps -----------------------------------------------------------------------------------


def test_bulk_request_caps_the_id_list_and_the_body(w, api):
    path = f"{BASE}/applications/document-requests/bulk"
    ids = [str(w.app.pk)] * 501
    resp = api(w.hm).post(path, {"ids": ids, "senderId": str(w.sender.pk)}, format="json")
    assert resp.status_code == 400
    big = api(w.hm).post(path, b"{}", content_type="application/json", CONTENT_LENGTH="2000000")
    assert big.status_code == 413
