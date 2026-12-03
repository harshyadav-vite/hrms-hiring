"""Shared world of the U22 tests: a published job, an application in Interview with a qualified
decision in the last round, and the people who act on it."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from apps.interviews.factories import InterviewDecisionFactory, InterviewFactory
from apps.interviews.models import InterviewDecision

BASE = "/api/v1/c/vdtc"
MB = 1024 * 1024
LINK = "https://careers.test/status/u22-token"


@pytest.fixture(autouse=True)
def fixed_status_link(monkeypatch):
    """U20 owns the real helper (``apps.candidates.status_links``); the tests use a fixed link."""
    from apps.documents import common

    monkeypatch.setattr(common, "status_link", lambda application: LINK)


@pytest.fixture(autouse=True)
def restore_uuid7_clock():
    from core import ids

    saved = (ids._last_ms, ids._counter)
    yield
    ids._last_ms, ids._counter = saved


def item(item_id, qtype, label, *, required=True, **validation):
    question = {"id": item_id, "type": qtype, "label": label, "required": required, "pii": "pii"}
    if validation:
        question["validation"] = validation
    return question


def valid_checklist() -> dict:
    """A checklist the engine accepts (the shared factory's ids are too short for it)."""
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [
            {
                "id": "sidentity",
                "title": "Identity",
                "items": [
                    item("qpancard", "file", "PAN card", accept=["pdf", "jpg"], maxSizeMb=1),
                    item(
                        "qdegree",
                        "file",
                        "Degree certificate",
                        accept=["pdf"],
                        maxSizeMb=2,
                        maxFiles=2,
                    ),
                    item("qbirthdate", "date", "Date of birth"),
                    item("qnotice", "short_text", "Notice period", required=False),
                ],
            }
        ],
    }


@pytest.fixture
def w(company, full_pipeline):
    """``w.p`` is the pipeline at Interview; the application has a Qualified decision (score 8)."""
    from apps.companies.models import SenderAddress

    p = full_pipeline("interview", company=company)
    p.checklist.schema = valid_checklist()
    p.checklist.save()
    decision = InterviewDecisionFactory(
        interview=p.interview,
        decision="qualified",
        score=Decimal("8.0"),
        decided_by=p.panel[0],
        panel_present=p.panel,
    )
    sender = SenderAddress.objects.create(
        company=company, from_name="HR", from_email="hr@vdtc.co.in", is_default=True
    )
    return SimpleNamespace(
        p=p,
        company=company,
        app=p.application,
        job=p.job,
        hr=p.hr,
        hm=p.hiring_manager,
        recruiter=p.recruiter,
        panel=p.panel[0],
        decision=decision,
        sender=sender,
    )


def change_decision(old, decision, *, score=Decimal("6.0")):
    """A changed decision: a new entry that supersedes ``old`` (the latest entry counts)."""
    return InterviewDecision.objects.create(
        interview=old.interview,
        round_no=old.round_no,
        decision=decision,
        score=score,
        decided_by=old.decided_by,
        change_reason="Re-assessed after the panel met again.",
        supersedes=old,
    )


def interview_in_round(application, round_no):
    return InterviewFactory(application=application, round_no=round_no, state="completed")
