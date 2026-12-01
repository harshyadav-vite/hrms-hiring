"""C5 (U18): the Idempotency-Key rules (CONTRACTS 4.9), over the W1 write endpoints.

Same key and same body: the stored answer is replayed (header ``Idempotent-Replay: true``) and no
second row or event appears. Same key and another body: 409 IDEMPOTENCY_KEY_REUSED. A write with no
key: 400 IDEMPOTENCY_KEY_REQUIRED. A stored answer never carries a secret.
"""

from __future__ import annotations

import uuid

from apps.companies.models import SenderAddress
from apps.masters.models import Department, Location
from core.models import Event

DEPT_URL = "/api/v1/c/{slug}/masters/departments"
LOC_URL = "/api/v1/c/{slug}/masters/locations"
SENDER_URL = "/api/v1/c/{slug}/senders"
DOMAINS_URL = "/api/v1/c/{slug}/allowed-domains"


def _key() -> str:
    return uuid.uuid4().hex


def test_same_key_same_body_replays_the_answer_without_a_second_row(api, hr_admin, co_a):
    client = api(hr_admin)
    url = DEPT_URL.format(slug=co_a.slug)
    body = {"name": "Idem Dept", "code": "IDM"}
    key = _key()

    first = client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == 201, first.content
    replay = client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert replay.status_code == 201
    assert replay["Idempotent-Replay"] == "true"
    assert replay.json() == first.json(), "the replay is the same answer, id included"
    assert Department.objects.filter(company=co_a, code="IDM").count() == 1


def test_a_replayed_create_writes_no_second_event(api, hr_admin, co_a):
    client = api(hr_admin)
    url = DEPT_URL.format(slug=co_a.slug)
    body = {"name": "Idem Events", "code": "IEV"}
    key = _key()
    client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    before = Event.objects.filter(event_type__startswith="masters.").count()
    client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert Event.objects.filter(event_type__startswith="masters.").count() == before


def test_same_key_with_another_body_is_a_409(api, hr_admin, co_a):
    client = api(hr_admin)
    url = DEPT_URL.format(slug=co_a.slug)
    key = _key()
    first = client.post(
        url, {"name": "Idem One", "code": "ID1"}, format="json", HTTP_IDEMPOTENCY_KEY=key
    )
    assert first.status_code == 201
    other = client.post(
        url, {"name": "Idem Two", "code": "ID2"}, format="json", HTTP_IDEMPOTENCY_KEY=key
    )
    assert other.status_code == 409
    assert other.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert not Department.objects.filter(company=co_a, code="ID2").exists()


def test_the_same_key_on_another_path_is_not_answered_with_the_first_answer(api, hr_admin, co_a):
    """A key names one request. Re-using it for a different endpoint must not hand back the first
    endpoint's answer (CONTRACTS 4.9: the stored record is keyed by method and path too)."""
    client = api(hr_admin)
    key = _key()
    first = client.post(
        DEPT_URL.format(slug=co_a.slug),
        {"name": "Path One", "code": "PT1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert first.status_code == 201
    second = client.post(
        LOC_URL.format(slug=co_a.slug),
        {"name": "Path One"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert second.get("Idempotent-Replay") != "true", "a replay of another endpoint's answer"
    assert second.status_code == 409, second.content
    assert second.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert not Location.objects.filter(company=co_a, name="Path One").exists()


def test_a_write_without_a_key_is_refused(api, hr_admin, co_a):
    client = api(hr_admin)
    client.auto_key = False
    resp = client.post(
        DEPT_URL.format(slug=co_a.slug), {"name": "No Key", "code": "NOK"}, format="json"
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    assert not Department.objects.filter(company=co_a, code="NOK").exists()


def test_a_malformed_key_is_refused(api, hr_admin, co_a):
    client = api(hr_admin)
    resp = client.post(
        DEPT_URL.format(slug=co_a.slug),
        {"name": "Bad Key", "code": "BKY"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="x",
    )
    assert resp.status_code == 400
    assert not Department.objects.filter(company=co_a, code="BKY").exists()


def test_a_replayed_sender_never_returns_its_login_password(api, tech_admin, co_a):
    client = api(tech_admin)
    client.put(DOMAINS_URL.format(slug=co_a.slug), {"domains": ["vdtc.co.in"]}, format="json")
    url = SENDER_URL.format(slug=co_a.slug)
    body = {
        "fromName": "Replay Careers",
        "fromEmail": "replay@vdtc.co.in",
        "loginUsername": "replay@vdtc.co.in",
        "loginPassword": "u18-replay-secret-9911",
    }
    key = _key()
    first = client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == 201, first.content
    replay = client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert replay.status_code == 201
    assert replay["Idempotent-Replay"] == "true"
    assert b"u18-replay-secret-9911" not in first.content
    assert b"u18-replay-secret-9911" not in replay.content
    assert SenderAddress.objects.filter(company=co_a, from_email="replay@vdtc.co.in").count() == 1


def test_a_replayed_put_does_not_write_a_second_event(api, tech_admin, co_a):
    client = api(tech_admin)
    url = DOMAINS_URL.format(slug=co_a.slug)
    key = _key()
    body = {"domains": ["vdtc.co.in", "vdtc-mail.co.in"]}
    first = client.put(url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == 200, first.content
    before = Event.objects.filter(event_type__contains="allowed_domains").count()
    replay = client.put(url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert replay.status_code == 200
    assert replay["Idempotent-Replay"] == "true"
    assert Event.objects.filter(event_type__contains="allowed_domains").count() == before


def test_a_key_used_by_another_user_is_not_a_replay(api, hr_admin, tech_admin, co_a):
    """The scope of a key is the user: a colleague's identical key starts a new request."""
    key = _key()
    url = DEPT_URL.format(slug=co_a.slug)
    first = api(tech_admin).post(
        url, {"name": "Scoped One", "code": "SC1"}, format="json", HTTP_IDEMPOTENCY_KEY=key
    )
    assert first.status_code == 201
    other = api(hr_admin).post(
        url, {"name": "Scoped Two", "code": "SC2"}, format="json", HTTP_IDEMPOTENCY_KEY=key
    )
    assert "Idempotent-Replay" not in other
    assert other.status_code in (409, 201)
    assert not (other.status_code == 201 and "Scoped One" in other.content.decode())
