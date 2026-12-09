"""Idempotency-Key handling for writes (CONTRACTS section 4.9, PostgreSQL only).

``BaseAPIView.initial`` calls ``begin`` and ``finalize_response`` calls ``finish``:

* header missing -> 400 ``IDEMPOTENCY_KEY_REQUIRED``
* same key, same request, finished -> the stored response again (header ``Idempotent-Replay: true``)
* same key, different request -> 409 ``IDEMPOTENCY_KEY_REUSED``
* same key still running -> 409 ``IDEMPOTENCY_IN_PROGRESS``
* only 2xx and 4xx responses are kept; a 5xx frees the key so the client can retry, unless the
  write had already committed (the 5xx is then kept so a retry does not repeat it)

This sits on top of database constraints and row-locked state checks in the services; it never
replaces them. Rows older than 24 hours are ignored and purged by ``core.purge_idempotency``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.utils import timezone

from core import crypto
from core.errors import Conflict, ValidationFailed
from core.models import IdempotencyRecord

RETENTION = dt.timedelta(hours=24)
STALE_IN_PROGRESS = dt.timedelta(minutes=5)  # a worker that died mid-request must not block forever
KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:\-]{8,80}$")
HEADER = "Idempotency-Key"


class Replay(Exception):
    """Raised from ``begin`` to short-circuit the view with the stored response."""

    def __init__(self, response: HttpResponse) -> None:
        super().__init__("idempotent replay")
        self.response = response


@dataclass
class Active:
    record_id: int


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def request_fingerprint(request) -> str:
    """Stable keyed hash (HMAC-SHA256) of method, path, query and body (parsed: key order and
    multipart boundaries do not matter)."""
    parts: dict = {
        "m": request.method,
        "p": request.path,
        "q": sorted(request.query_params.lists()) if hasattr(request, "query_params") else [],
    }
    data = request.data
    if hasattr(data, "lists"):  # multipart / form
        parts["fields"] = sorted((k, list(v)) for k, v in data.lists())
    else:
        parts["body"] = data
    files = []
    for name, uploaded in sorted(getattr(request, "FILES", {}).items()):
        content = uploaded.read()
        uploaded.seek(0)
        files.append([name, uploaded.name, uploaded.size, _digest(content)])
    parts["files"] = files
    canonical = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    # Keyed: the stored hash must not let a database reader test guesses of the body (a salary
    # amount, for one) against a plain SHA-256. Replays behave the same: same request, same hash.
    return crypto.keyed_hash(canonical, purpose="idempotency")


def _same_request(record: IdempotencyRecord, request, fingerprint: str) -> bool:
    return (
        record.request_hash == fingerprint
        and record.method == request.method
        and record.path == request.path[:300]
    )


def _replay(record: IdempotencyRecord, request) -> Replay:
    response = HttpResponse(
        record.response_body or "",
        status=record.status_code or 200,
        content_type=record.content_type or "application/json",
    )
    response["Idempotent-Replay"] = "true"
    response["X-Request-Id"] = getattr(request._request, "request_id", "")
    return Replay(response)


def begin(request, *, scope: str) -> Active:
    key = (request.headers.get(HEADER) or "").strip()
    if not key:
        raise ValidationFailed(
            "This request needs an Idempotency-Key header so it can be retried safely.",
            code="IDEMPOTENCY_KEY_REQUIRED",
        )
    if not KEY_PATTERN.match(key):
        raise ValidationFailed(
            "The Idempotency-Key header must be 8 to 80 letters, digits, dots, colons or hyphens.",
            code="IDEMPOTENCY_KEY_REQUIRED",
        )
    fingerprint = request_fingerprint(request)
    now = timezone.now()
    try:
        with transaction.atomic():
            record = IdempotencyRecord.objects.create(
                key=key,
                scope=scope,
                method=request.method,
                path=request.path[:300],
                request_hash=fingerprint,
            )
        return Active(record.pk)
    except IntegrityError:
        pass

    record = IdempotencyRecord.objects.filter(scope=scope, key=key).first()
    if record is None:  # purged between the insert and the read: just try once more
        return begin(request, scope=scope)

    expired = record.created_at < now - RETENTION
    stale = record.state == IdempotencyRecord.STATE_IN_PROGRESS and (
        record.created_at < now - STALE_IN_PROGRESS
    )
    if expired or stale:
        taken = IdempotencyRecord.objects.filter(pk=record.pk, created_at=record.created_at).update(
            method=request.method,
            path=request.path[:300],
            request_hash=fingerprint,
            state=IdempotencyRecord.STATE_IN_PROGRESS,
            status_code=None,
            response_body=None,
            created_at=now,
        )
        if taken:
            return Active(record.pk)
        raise _in_progress()

    if not _same_request(record, request, fingerprint):
        raise Conflict(
            "This Idempotency-Key was already used for a different request. "
            "Use a new key for a new action.",
            code="IDEMPOTENCY_KEY_REUSED",
        )
    if record.state == IdempotencyRecord.STATE_DONE:
        raise _replay(record, request)
    raise _in_progress()


def _in_progress() -> Conflict:
    return Conflict(
        "The same request is still being processed. Wait a moment before trying again.",
        code="IDEMPOTENCY_IN_PROGRESS",
    )


def finish(active: Active, response, *, committed: bool = False) -> None:
    """Store a 2xx/4xx response against the key; free the key after a 5xx, unless the request's
    transaction already committed (then a retry would repeat the write, so the answer is kept)."""
    if response.status_code >= 500 and not committed:
        IdempotencyRecord.objects.filter(pk=active.record_id).delete()
        return
    if hasattr(response, "render") and not getattr(response, "is_rendered", True):
        response.render()  # so the stored bytes are exactly what the client received
    body = response.content.decode("utf-8") if getattr(response, "content", b"") else ""
    IdempotencyRecord.objects.filter(pk=active.record_id).update(
        state=IdempotencyRecord.STATE_DONE,
        status_code=response.status_code,
        response_body=body,
        content_type=response.get("Content-Type", "")[:100],
    )
