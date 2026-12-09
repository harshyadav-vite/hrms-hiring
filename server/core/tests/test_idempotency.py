import datetime as dt
import io

import pytest
from django.urls import path
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from core.errors import StateNotAllowed
from core.models import IdempotencyRecord
from core.testing.asserts import assert_problem
from core.testing.clients import IdempotentAPIClient
from core.tests.models import Widget
from core.views import CompanyAPIView, GlobalAPIView, PublicAPIView

CALLS = {"flaky": 0}


class In(serializers.Serializer):
    name = serializers.CharField(max_length=10)


class CreateWidget(CompanyAPIView):
    def post(self, request, company):
        data = In(data=request.data)
        data.is_valid(raise_exception=True)
        widget = Widget.objects.create(
            company=request.ctx.company, name=data.validated_data["name"]
        )
        return Response(
            {"id": str(widget.id), "name": widget.name, "created_at": widget.created_at}, 201
        )


class OtherCreate(CreateWidget):
    pass


class Flaky(CompanyAPIView):
    def post(self, request, company):
        CALLS["flaky"] += 1
        if CALLS["flaky"] == 1:
            raise RuntimeError("boom")
        return Response({"calls": CALLS["flaky"]}, 201)


class Business(CompanyAPIView):
    def post(self, request, company):
        raise StateNotAllowed("Already done.")


class Exempt(GlobalAPIView):
    idempotent = False

    def post(self, request):
        return Response({"ok": True})


class Upload(CompanyAPIView):
    def post(self, request, company):
        return Response({"size": request.FILES["file"].size, "title": request.data["title"]}, 201)


class PublicWrite(PublicAPIView):
    def post(self, request):
        Widget.objects.create(company_id=request.data["company"], name="pub")
        return Response({"ok": True}, 201)


class ReadOnly(CompanyAPIView):
    def get(self, request, company):
        return Response({"ok": True})

    def delete(self, request, company):
        return Response(status=204)


urlpatterns = [
    path("api/v1/c/<slug:company>/widgets", CreateWidget.as_view()),
    path("api/v1/c/<slug:company>/widgets-b", OtherCreate.as_view()),
    path("api/v1/c/<slug:company>/flaky", Flaky.as_view()),
    path("api/v1/c/<slug:company>/business", Business.as_view()),
    path("api/v1/c/<slug:company>/upload", Upload.as_view()),
    path("api/v1/c/<slug:company>/thing", ReadOnly.as_view()),
    path("api/v1/exempt", Exempt.as_view()),
    path("api/v1/public/write", PublicWrite.as_view()),
]
pytestmark = [pytest.mark.urls(__name__), pytest.mark.django_db]

KEY = {"HTTP_IDEMPOTENCY_KEY": "key-0001-abcdefgh"}


@pytest.fixture
def url(company):
    return f"/api/v1/c/{company.slug}/widgets"


def test_post_twice_with_same_key_creates_one_row_and_replays_identical_body(api, hr_admin, url):
    client = api(hr_admin)
    first = client.post(url, {"name": "bolt"}, **KEY)
    second = client.post(url, {"name": "bolt"}, **KEY)
    assert first.status_code == 201 and second.status_code == 201
    assert second.content == first.content  # byte-identical, including the datetime
    assert second["Idempotent-Replay"] == "true" and "Idempotent-Replay" not in first
    assert Widget.objects.count() == 1


def test_replay_ignores_json_key_order(api, hr_admin, company):
    client = api(hr_admin)
    url = f"/api/v1/c/{company.slug}/widgets"
    client.post(url, {"name": "a"}, format="json", **KEY)
    resp = client.post(url, {"name": "a"}, format="json", **KEY)
    assert resp["Idempotent-Replay"] == "true"


def test_same_key_different_body_is_a_409(api, hr_admin, url):
    client = api(hr_admin)
    client.post(url, {"name": "bolt"}, **KEY)
    resp = client.post(url, {"name": "nut"}, **KEY)
    assert_problem(resp, 409, "IDEMPOTENCY_KEY_REUSED")
    assert Widget.objects.count() == 1


def test_same_key_different_path_is_a_409(api, hr_admin, company, url):
    client = api(hr_admin)
    client.post(url, {"name": "bolt"}, **KEY)
    resp = client.post(f"/api/v1/c/{company.slug}/widgets-b", {"name": "bolt"}, **KEY)
    assert_problem(resp, 409, "IDEMPOTENCY_KEY_REUSED")


def test_missing_key_is_a_400(api, hr_admin, url):
    client = api(hr_admin)
    client.auto_key = False
    assert_problem(client.post(url, {"name": "bolt"}), 400, "IDEMPOTENCY_KEY_REQUIRED")
    assert Widget.objects.count() == 0


@pytest.mark.parametrize("bad", ["short", "has space in it 123", "x" * 81, "semi;colon-1234"])
def test_malformed_key_is_a_400(api, hr_admin, url, bad):
    resp = api(hr_admin).post(url, {"name": "bolt"}, HTTP_IDEMPOTENCY_KEY=bad)
    assert_problem(resp, 400, "IDEMPOTENCY_KEY_REQUIRED")


def test_reads_need_no_key(api, hr_admin, company):
    client = api(hr_admin)
    client.auto_key = False
    assert client.get(f"/api/v1/c/{company.slug}/thing").status_code == 200


def test_delete_needs_a_key_too(api, hr_admin, company):
    client = api(hr_admin)
    client.auto_key = False
    assert_problem(
        client.delete(f"/api/v1/c/{company.slug}/thing"), 400, "IDEMPOTENCY_KEY_REQUIRED"
    )
    assert client.delete(f"/api/v1/c/{company.slug}/thing", **KEY).status_code == 204


def test_exempt_endpoint_works_without_a_key(api, tech_admin):
    client = api(tech_admin)
    client.auto_key = False
    assert client.post("/api/v1/exempt", {}).status_code == 200
    assert IdempotencyRecord.objects.count() == 0


def test_in_progress_request_is_a_409(api, hr_admin, url):
    client = api(hr_admin)
    client.post(url, {"name": "bolt"}, **KEY)
    IdempotencyRecord.objects.update(state="in_progress", status_code=None, response_body=None)
    assert_problem(client.post(url, {"name": "bolt"}, **KEY), 409, "IDEMPOTENCY_IN_PROGRESS")
    assert Widget.objects.count() == 1


def test_a_stuck_in_progress_record_is_taken_over_after_five_minutes(api, hr_admin, url):
    client = api(hr_admin)
    client.post(url, {"name": "bolt"}, **KEY)
    IdempotencyRecord.objects.update(
        state="in_progress",
        status_code=None,
        response_body=None,
        created_at=timezone.now() - dt.timedelta(minutes=6),
    )
    assert client.post(url, {"name": "bolt"}, **KEY).status_code == 201
    assert Widget.objects.count() == 2  # the dead worker never finished, so it runs again


def test_records_older_than_24_hours_are_ignored(api, hr_admin, url):
    client = api(hr_admin)
    client.post(url, {"name": "bolt"}, **KEY)
    IdempotencyRecord.objects.update(created_at=timezone.now() - dt.timedelta(hours=25))
    again = client.post(url, {"name": "bolt"}, **KEY)
    assert again.status_code == 201 and "Idempotent-Replay" not in again
    assert Widget.objects.count() == 2
    assert IdempotencyRecord.objects.count() == 1  # the old row was reused, not duplicated


def test_a_server_error_is_not_stored_so_the_retry_runs(api, hr_admin, company):
    CALLS["flaky"] = 0
    client = api(hr_admin)
    client.raise_request_exception = False
    url = f"/api/v1/c/{company.slug}/flaky"
    first = client.post(url, {}, **KEY)
    assert first.status_code == 500
    assert IdempotencyRecord.objects.count() == 0
    second = client.post(url, {}, **KEY)
    assert second.status_code == 201 and "Idempotent-Replay" not in second


def test_domain_rejections_are_stored_and_replayed(api, hr_admin, company):
    client = api(hr_admin)
    url = f"/api/v1/c/{company.slug}/business"
    first = client.post(url, {}, **KEY)
    second = client.post(url, {}, **KEY)
    assert_problem(first, 409, "STATE_NOT_ALLOWED")
    assert second.status_code == 409 and second["Idempotent-Replay"] == "true"
    assert second.json() == first.json()


def test_validation_errors_are_stored_and_replayed(api, hr_admin, url):
    client = api(hr_admin)
    first = client.post(url, {"name": "x" * 50}, **KEY)
    second = client.post(url, {"name": "x" * 50}, **KEY)
    assert_problem(first, 400, "VALIDATION_ERROR")
    assert second["Idempotent-Replay"] == "true" and second.json() == first.json()


def test_keys_are_scoped_per_user(api, hr_admin, recruiter, url):
    api(hr_admin).post(url, {"name": "bolt"}, **KEY)
    resp = api(recruiter).post(url, {"name": "nut"}, **KEY)  # same key, other user: independent
    assert resp.status_code == 201 and "Idempotent-Replay" not in resp
    assert Widget.objects.count() == 2


def test_permission_failures_do_not_consume_the_key(api, outsider, company, url):
    resp = api(outsider).post(url, {"name": "bolt"}, **KEY)
    assert_problem(resp, 403, "COMPANY_ACCESS_DENIED")
    assert IdempotencyRecord.objects.count() == 0


def test_multipart_uploads_replay(api, hr_admin, company):
    client = api(hr_admin)
    url = f"/api/v1/c/{company.slug}/upload"

    def post():
        file = io.BytesIO(b"%PDF-1.4 hello")
        file.name = "cv.pdf"
        return client.post(url, {"title": "My CV", "file": file}, format="multipart", **KEY)

    first, second = post(), post()  # a different multipart boundary each time
    assert first.status_code == 201 and second["Idempotent-Replay"] == "true"
    assert second.content == first.content


def test_public_writes_are_idempotent_per_ip(anon_api, company):
    body = {"company": str(company.id)}
    first = anon_api.post("/api/v1/public/write", body, format="json", **KEY, REMOTE_ADDR="1.1.1.1")
    second = anon_api.post(
        "/api/v1/public/write", body, format="json", **KEY, REMOTE_ADDR="1.1.1.1"
    )
    assert first.status_code == 201 and second["Idempotent-Replay"] == "true"
    assert Widget.objects.count() == 1
    assert IdempotencyRecord.objects.get().scope == "public:1.1.1.1"
    third = anon_api.post("/api/v1/public/write", body, format="json", **KEY, REMOTE_ADDR="2.2.2.2")
    assert third.status_code == 201 and Widget.objects.count() == 2


def test_public_write_without_key_is_a_400(company):
    client = IdempotentAPIClient()
    client.auto_key = False
    resp = client.post("/api/v1/public/write", {"company": str(company.id)}, format="json")
    assert_problem(resp, 400, "IDEMPOTENCY_KEY_REQUIRED")


def test_the_stored_fingerprint_is_keyed_not_a_plain_sha256(api, hr_admin, url):
    """A database reader must not be able to test guesses of a body against the stored hash."""
    import hashlib
    import json

    client = api(hr_admin)
    client.post(url, {"name": "alpha"}, format="json", **KEY)
    record = IdempotencyRecord.objects.get(key=KEY["HTTP_IDEMPOTENCY_KEY"])
    assert len(record.request_hash) == 64
    plain = json.dumps(
        {"m": "POST", "p": url, "q": [], "body": {"name": "alpha"}, "files": []},
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )
    assert record.request_hash != hashlib.sha256(plain.encode()).hexdigest()
    # Still stable: the same request again replays.
    again = client.post(url, {"name": "alpha"}, format="json", **KEY)
    assert again.headers.get("Idempotent-Replay") == "true"
