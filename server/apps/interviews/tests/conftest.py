"""Shared world for the interview tests (U21)."""

from __future__ import annotations

import datetime as dt
import importlib.util

import pytest
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.companies.models import SenderAddress
from apps.jobs.factories import JobPostFactory, build_scoping_world
from core import ids

BASE = "/api/v1/c/vdtc"

if importlib.util.find_spec("apps.candidates.status_links") is None:  # U20 not on main yet

    @pytest.fixture(autouse=True)
    def _status_link_stub(monkeypatch):
        """``apps.candidates.status_links.status_link_for`` is U20's; until it is on main the
        interview emails get a fixed link built from the application id."""
        monkeypatch.setattr(
            "apps.interviews.links.status_link",
            lambda application: f"http://localhost:5221/status/tok-{application.pk}",
        )


@pytest.fixture(autouse=True)
def restore_uuid7_clock():
    saved = (ids._last_ms, ids._counter)
    yield
    ids._last_ms, ids._counter = saved


@pytest.fixture
def w(company):
    """The scoping world plus a sender, a shortlisted application on job ``j1`` and helpers."""
    world = build_scoping_world(company)
    world.sender = SenderAddress.objects.create(
        company=company, from_name="VDTC HR", from_email="hr@vdtc.co.in"
    )
    world.job = JobPostFactory(
        company=company,
        state="published",
        requisition__department=world.d1,
        rounds=[{"no": 1, "name": "Technical"}, {"no": 2, "name": "HR"}],
        recruiters=[world.rec],
        panel=[world.panel_user, world.other_panelist],
    )
    world.short = ApplicationFactory(job_post=world.job, stage="shortlisted")
    return world


def soon(days: int = 5, hour: int = 10) -> dt.datetime:
    """A future start on the hour, in UTC."""
    base = timezone.now() + dt.timedelta(days=days)
    return base.replace(hour=hour, minute=0, second=0, microsecond=0)


def iso(value: dt.datetime) -> str:
    return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def post(client, url: str, body=None, **extra):
    return client.post(f"{BASE}/{url}", body or {}, format="json", **extra)


def schedule_body(starts_at=None, **over) -> dict:
    body = {
        "roundNo": 1,
        "startsAt": iso(starts_at or soon()),
        "durationMinutes": 30,
        "mode": "in_person",
        "venue": "Head office, 3rd floor",
        "candidateNote": "Bring your ID",
    }
    body.update(over)
    return body
