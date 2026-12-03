"""C3 permission matrix by HTTP (U24): one allowed and one denied role per W2 endpoint, from CONTRACTS 4.6.

The staff users come from the pipeline builder (HR admin, recruiter, hiring manager of the job) plus
a panel member who sits on no job, so the panel keys stay out of reach. Every denied role must get
403 FORBIDDEN or COMPANY_ACCESS_DENIED. Allowed roles only have to avoid 401/403.
"""

from __future__ import annotations

import pytest

from apps.applications.pipeline import build_full_pipeline
from core.testing.asserts import assert_permission_matrix
from tests.integration.w2.helpers import base, requisition_body

pytestmark = pytest.mark.django_db


@pytest.fixture
def world(company, make_user):
    p = build_full_pipeline("applied", company=company)
    p.outsider_panel = make_user(company=company, roles=["panel_member"])
    return p


def a(world, name):
    return getattr(world, name)


@pytest.mark.parametrize(
    ("label", "method", "path", "allowed", "denied", "data"),
    [
        (
            "requisitions list",
            "get",
            "requisitions",
            ["hr", "recruiter", "hiring_manager"],
            ["outsider_panel"],
            None,
        ),
        (
            "requisition raise",
            "post",
            "requisitions",
            ["hr", "hiring_manager"],
            ["recruiter", "outsider_panel"],
            "requisition",
        ),
        (
            "requisition approve",
            "post",
            "requisitions/{req}/approve",
            ["hr"],
            ["hiring_manager", "recruiter"],
            None,
        ),
        ("job create", "post", "jobs", ["recruiter"], ["outsider_panel"], "job"),
        ("job publish", "post", "jobs/{job}/publish", ["hr"], ["recruiter"], None),
        ("job clone", "post", "jobs/{job}/clone", ["recruiter"], ["outsider_panel"], None),
        (
            "job reviews",
            "get",
            "jobs/{job}/reviews",
            ["recruiter"],
            [],
            None,
        ),  # an invisible job is 404 (CONTRACTS 5.3), covered by the isolation sweep
        (
            "test set save",
            "put",
            "jobs/{job}/assessment",
            ["hiring_manager"],
            ["recruiter"],
            "testset",
        ),
        (
            "checklist save",
            "put",
            "jobs/{job}/document-checklist",
            ["hiring_manager"],
            ["recruiter"],
            "checklist",
        ),
        ("offer template upload", "post", "offer-templates", ["hr"], ["recruiter"], None),
        ("form templates list", "get", "form-templates", ["recruiter"], ["outsider_panel"], None),
        ("applications list", "get", "applications", ["recruiter"], ["outsider_panel"], None),
        (
            "application move",
            "post",
            "applications/{app}/move",
            ["recruiter"],
            ["hiring_manager"],
            "move",
        ),
        (
            "application reject",
            "post",
            "applications/{app}/reject",
            ["recruiter"],
            ["hiring_manager"],
            None,
        ),
        (
            "application restore",
            "post",
            "applications/{app}/restore",
            ["hr"],
            ["recruiter"],
            "restore",
        ),
        (
            "application unmask",
            "post",
            "applications/{app}/unmask-compensation",
            ["hr"],
            ["recruiter"],
            "unmask",
        ),
        ("outbound message log", "get", "outbound-messages", ["hr"], ["recruiter"], None),
    ],
)
def test_matrix(api, company, world, label, method, path, allowed, denied, data):
    ids = {
        "req": world.job.requisition_id,
        "job": world.job.pk,
        "app": world.application.pk,
    }
    url = f"{base(company)}/{path.format(**ids)}"
    bodies = {
        "requisition": lambda user: requisition_body(world.department),
        "job": lambda user: {"requisitionId": str(world.job.requisition_id), "title": "Matrix", "openings": 1},
        "testset": lambda user: {"maxMarks": 50, "passMarks": 20, "instructions": "Answer all."},
        "checklist": lambda user: {"schema": {"schemaVersion": 1, "kind": "checklist", "settings": {"layout": "single"}, "sections": []}},
        "move": lambda user: {"toStage": "screening"},
        "restore": lambda user: {"reason": "Strong referral"},
        "unmask": lambda user: {"reason": "Offer approval"},
    }  # fmt: skip
    factory = bodies.get(data) if data else None
    # the people: allowed = the named roles from the pipeline, denied = the same names
    people = {
        "hr": world.hr,
        "recruiter": world.recruiter,
        "hiring_manager": world.hiring_manager,
        "outsider_panel": world.outsider_panel,
    }
    assert_permission_matrix(
        url,
        method,
        allowed=[people[n] for n in allowed],
        denied=[people[n] for n in denied],
        data_factory=factory,
    )
