"""Assertion helpers (CONTRACTS section 4.25). Import: ``from core.testing.asserts import ...``."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

import pytest

from core.errors import DomainError

# CONTRACTS section 6.4: keys that must never appear in a public (candidate-facing) payload.
INTERNAL_FIELDS = frozenset(
    k.lower()
    for k in (
        "score scores marks maxMarks passMarks testSet assessment assessments answerKey paper "
        "papers decision decisions panel panelPresent note notes tags knockoutFlags salary "
        "negotiatedSalary budgetMin budgetMax requisition requisitionId stage subStage createdBy "
        "updatedBy verifiedBy "
        "decidedBy enteredBy releasedBy raisedBy hiringManager recruiters emailHash phoneHash "
        "statusTokenHash codeHash ip ipAddress userAgent internal"
    ).split()
)


def _flat(key: str) -> str:
    return key.replace("_", "").replace("-", "").lower()


def assert_problem(resp, status: int, code: str) -> dict:
    """The response is a problem+json with this status and machine code; returns the body."""
    assert resp.status_code == status, (
        f"expected {status}, got {resp.status_code}: {resp.content[:300]!r}"
    )
    assert resp["Content-Type"].startswith("application/problem+json"), resp["Content-Type"]
    body = resp.json()
    assert body.get("code") == code, f"expected code {code}, got {body}"
    assert body.get("title") and body.get("detail") is not None
    assert body.get("traceId"), "problem body must carry traceId"
    return body


def assert_runs_twice(fn: Callable[[], Any], *, code: str, model=None) -> Any:
    """Run a state change twice: the first succeeds, the second raises ``DomainError(code)`` and
    creates no extra row of ``model``. Returns the first result."""
    result = fn()
    after_first = model.objects.count() if model is not None else None
    with pytest.raises(DomainError) as caught:
        fn()
    assert caught.value.code == code, f"expected {code}, got {caught.value.code}"
    if model is not None:
        assert model.objects.count() == after_first, "second run must not create another row"
    return result


def assert_event(event_type: str, *, subject=None, count: int = 1) -> None:
    from core.models import Event

    qs = Event.objects.filter(event_type=event_type)
    if subject is not None:
        qs = qs.filter(subject_id=subject.pk)
    found = qs.count()
    assert found == count, f"expected {count} '{event_type}' event(s), found {found}"


def assert_other_company_denied(api_client, method: str, url: str, data=None) -> None:
    """A user of another company gets 403 COMPANY_ACCESS_DENIED or 404 NOT_FOUND, never success."""
    resp = (
        getattr(api_client, method.lower())(url, data, format="json")
        if data is not None
        else (getattr(api_client, method.lower())(url))
    )
    assert resp.status_code in (403, 404), (
        f"other company got {resp.status_code}: {resp.content[:200]!r}"
    )
    code = resp.json().get("code")
    assert code in {"COMPANY_ACCESS_DENIED", "NOT_FOUND"}, code


def assert_permission_matrix(
    url: str,
    method: str,
    *,
    allowed: Iterable,
    denied: Iterable,
    data_factory: Callable | None = None,
) -> None:
    """``allowed`` users are not refused for permission (any other outcome is fine, e.g. 400/404 on
    empty data); ``denied`` users get 403 FORBIDDEN or COMPANY_ACCESS_DENIED."""
    from core.testing.clients import client_for

    for expect_allowed, users in ((True, allowed), (False, denied)):
        for user in users:
            client = client_for(user)
            data = data_factory(user) if data_factory else None
            call = getattr(client, method.lower())
            resp = call(url, data, format="json") if data is not None else call(url)
            label = f"{method} {url} as {user.email}"
            if expect_allowed:
                assert resp.status_code not in (401, 403), (
                    f"{label} was refused: {resp.content[:200]!r}"
                )
            else:
                assert resp.status_code == 403, f"{label} should be 403, got {resp.status_code}"
                assert resp.json()["code"] in {"FORBIDDEN", "COMPANY_ACCESS_DENIED"}


def assert_no_internal_fields(payload: Any, *, extra: Iterable[str] = ()) -> None:
    """Walk a public JSON payload: no internal key (any casing) and no staff user email values."""
    banned = INTERNAL_FIELDS | {_flat(k) for k in extra}
    staff_emails = _staff_emails()

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                assert _flat(str(key)) not in banned, (
                    f"internal field '{key}' at {path or '<root>'}"
                )
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")
        elif isinstance(node, str) and node.strip().lower() in staff_emails:
            raise AssertionError(f"staff email value at {path}")

    walk(payload, "")


def _staff_emails() -> set[str]:
    try:
        from apps.accounts.models import User

        return set(User.objects.values_list("email", flat=True))
    except Exception:  # noqa: BLE001 - no database in this test
        return set()


_MASKED_EMAIL = re.compile(r"^[^@\s]{1,2}\*{4}@[^@\s]+\.[^@\s]+$")
_MASKED_PHONE = re.compile(r"^\+\d{1,3} ••••• \d{5}$")


def assert_masked_email(value: str) -> None:
    assert _MASKED_EMAIL.match(value or ""), f"not a masked email: {value!r}"


def assert_masked_phone(value: str) -> None:
    assert _MASKED_PHONE.match(value or ""), f"not a masked phone: {value!r}"
