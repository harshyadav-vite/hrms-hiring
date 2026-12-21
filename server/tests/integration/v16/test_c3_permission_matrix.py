"""Permission matrix for every new v1.6 key (U58; SEC-V16-03).

``jobs.defaults.manage``, ``applications.tags.manage``, ``masters.manage`` on the new endpoints, and
``companies.create`` on the admin company endpoints. Allowed: the holder and the technical admin.
Denied: every other role of the company, with 403 FORBIDDEN (or COMPANY_ACCESS_DENIED).
"""

from __future__ import annotations

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Tag
from apps.jobs.factories import JobPostFactory
from core.testing.asserts import assert_permission_matrix
from tests.integration.v16.helpers import ok
from tests.integration.w2.helpers import base

pytestmark = pytest.mark.django_db

DENIED_ROLES = ("recruiter", "hiring_manager", "panel_user")


@pytest.fixture
def roles(hr_admin, tech_admin, recruiter, hiring_manager, panel_user):
    return {
        "allowed": [hr_admin, tech_admin],
        "denied": [recruiter, hiring_manager, panel_user],
    }


def test_jobs_defaults_manage_key(company, roles):
    url = f"{base(company)}/settings/rehire-defaults"
    assert_permission_matrix(url, "get", **roles)
    assert_permission_matrix(
        url,
        "put",
        **roles,
        data_factory=lambda _u: {
            "stageTemplateId": None,
            "formTemplateId": None,
            "visibility": "link_only",
        },
    )
    assert_permission_matrix(f"{url}/standard-form", "post", **roles, data_factory=lambda _u: {})


def test_applications_tags_manage_key(company, hr_admin, roles, api):
    admin_only = {"allowed": roles["allowed"], "denied": roles["denied"]}
    assert_permission_matrix(f"{base(company)}/tags/admin", "get", **admin_only)
    job = JobPostFactory(company=company, state="published")
    app = ApplicationFactory(job_post=job, company=company, stage="applied")
    tag = Tag.objects.create(company=company, name="Matrix tag")
    tag2 = Tag.objects.create(company=company, name="Matrix target")
    assert_permission_matrix(
        f"{base(company)}/tags/{tag.pk}",
        "patch",
        **admin_only,
        data_factory=lambda _u: {"name": "Matrix tag"},
    )
    assert_permission_matrix(
        f"{base(company)}/tags/{tag.pk}/deactivate",
        "post",
        **admin_only,
        data_factory=lambda _u: {"reason": "Matrix check"},
    )
    assert_permission_matrix(
        f"{base(company)}/tags/{tag2.pk}/activate",
        "post",
        **admin_only,
        data_factory=lambda _u: {},
    )
    assert_permission_matrix(
        f"{base(company)}/tags/{tag.pk}/merge",
        "post",
        **admin_only,
        data_factory=lambda _u: {"targetId": str(tag2.pk)},
    )
    assert app.pk  # the application exists for the tag routes; the grid of tags is not changed here


def test_masters_manage_key_on_the_new_endpoints(company, hr_admin, api, roles):
    b = base(company)
    assert_permission_matrix(
        f"{b}/masters/reasons",
        "post",
        **roles,
        data_factory=lambda u: {"label": f"Matrix {u.pk.hex[:6]}", "category": "offer_revise"},
    )
    assert_permission_matrix(
        f"{b}/masters/signatories",
        "post",
        **roles,
        data_factory=lambda u: {"name": f"Signer {u.pk.hex[:6]}", "title": "HR"},
    )
    lst = ok(
        api(hr_admin).post(f"{b}/masters/answer-lists", {"name": "Matrix list"}, format="json"), 201
    )
    assert_permission_matrix(
        f"{b}/masters/answer-lists/{lst['id']}/items",
        "put",
        **roles,
        data_factory=lambda _u: {"items": [{"label": "Immediate"}]},
    )
    assert_permission_matrix(
        f"{b}/masters/skills/bulk-create",
        "post",
        **roles,
        data_factory=lambda u: {"names": [f"Skill {u.pk.hex[:6]}"]},
    )


def test_companies_create_key_on_the_admin_endpoints(
    hr_admin, recruiter, hiring_manager, panel_user, tech_admin
):
    url = "/api/v1/admin/companies"  # the technical admin area (companies.create)
    assert_permission_matrix(
        url,
        "get",
        allowed=[tech_admin],
        denied=[hr_admin, recruiter, hiring_manager, panel_user],
    )
    assert_permission_matrix(
        url,
        "post",
        allowed=[tech_admin],
        denied=[hr_admin, recruiter, hiring_manager, panel_user],
        data_factory=lambda _u: {},
    )
