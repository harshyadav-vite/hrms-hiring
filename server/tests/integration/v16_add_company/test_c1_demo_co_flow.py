"""C1 (U43): Demo Co, end to end over HTTP.

The technical admin creates "Demo Co" through ``POST /api/v1/admin/companies``, copying VDTC's
masters (every kind, the v1.6 kinds included), stages, email templates and the offer template, with
an HR admin as a first person. The counts match what VDTC holds, nothing of Demo Co points back at
VDTC, the HR admin finishes set-up, a job is created, approved and published, and the public
careers link lists it.
"""

from __future__ import annotations

import pytest

from apps.accounts.models import CompanyMembership
from apps.companies.models import Company
from apps.masters.kinds import KINDS
from apps.masters.models import AnswerListItem, Department, Location
from apps.messaging.models import EmailTemplate
from apps.offers.models import OfferTemplate
from apps.stages.models import PipelineStage, StageTemplate
from tests.integration.v16_add_company.helpers import (
    ADMIN,
    DEMO,
    base,
    dangling_references,
    demo_payload,
    ok,
    setup_checklist,
)
from tests.integration.w2.helpers import build_ready_job, publish_ready_job

pytestmark = pytest.mark.django_db


@pytest.fixture
def created(api, tech_admin, vdtc, demo_hr):
    """The wizard's create call and its answer (C1 reads both; other tests use ``demo``)."""
    resp = api(tech_admin).post(
        ADMIN, demo_payload(members=[{"userId": str(demo_hr.pk), "roles": ["hr_admin"]}])
    )
    assert resp.status_code == 201, resp.content
    return resp.json()


def test_the_wizard_copies_every_master_kind_with_the_same_counts(created, vdtc):
    demo = Company.objects.get(slug=DEMO["slug"])
    initialised = created["initialised"]
    assert created["members"] == 1
    assert created["warnings"] == []  # an HR admin is present: no warning
    for slug, kind in KINDS.items():
        expected = kind.model.objects.filter(company=vdtc, status="active").count()
        assert expected > 0, f"seed gap: VDTC has no active {slug}"
        assert initialised["masters"][slug]["created"] == expected, slug
        assert kind.model.objects.filter(company=demo).count() == expected, slug
        assert kind.model.objects.filter(company=demo, status="inactive").count() == 0, slug


def test_the_v16_masters_come_along_with_their_children_and_fields(created, vdtc):
    demo = Company.objects.get(slug=DEMO["slug"])
    initialised = created["initialised"]["masters"]
    for slug in ("skills", "qualifications", "answer-lists", "reasons", "signatories"):
        assert initialised[slug]["created"] > 0, slug
    assert initialised["answer-lists"]["itemsCreated"] == 3
    assert AnswerListItem.objects.filter(company=demo).count() == 3
    # The location address (v1.6 extra field) is copied with its row.
    vdtc_addresses = set(
        Location.objects.filter(company=vdtc, status="active").values_list("address", flat=True)
    )
    demo_addresses = set(Location.objects.filter(company=demo).values_list("address", flat=True))
    assert vdtc_addresses == demo_addresses
    assert "" not in demo_addresses


def test_stages_email_and_offer_templates_are_copied(created, vdtc):
    demo = Company.objects.get(slug=DEMO["slug"])
    initialised = created["initialised"]
    assert initialised["stages"]["stagesCreated"] == 1
    assert initialised["stages"]["templatesCreated"] == 1
    assert PipelineStage.objects.filter(company=demo, name="Phone screen").exists()
    assert StageTemplate.objects.get(company=demo, name="Standard").is_default
    vdtc_mails = EmailTemplate.objects.filter(company=vdtc).count()
    assert initialised["emailTemplates"]["copied"] == vdtc_mails
    assert EmailTemplate.objects.filter(company=demo, subject="Edited at VDTC").exists()
    assert initialised["offerTemplates"]["copied"] == 1
    assert OfferTemplate.objects.filter(company=demo).count() == 1


def test_nothing_of_demo_co_points_back_at_vdtc(created, vdtc):
    demo = Company.objects.get(slug=DEMO["slug"])
    assert dangling_references(demo) == []


def test_the_copy_leaves_vdtc_untouched(created, vdtc):
    from apps.masters.kinds import KINDS as _K

    demo = Company.objects.get(slug=DEMO["slug"])
    before = {slug: kind.model.objects.filter(company=vdtc).count() for slug, kind in _K.items()}
    assert not demo.senders.exists()  # mail server settings and senders are never copied
    for slug, kind in _K.items():
        assert kind.model.objects.filter(company=vdtc).count() == before[slug], slug
    assert set(vdtc.senders.values_list("id", flat=True)) == set()


def test_the_hr_admin_is_a_member_of_demo_co_only(created, demo_hr, vdtc):
    demo = Company.objects.get(slug=DEMO["slug"])
    membership = CompanyMembership.objects.get(user=demo_hr, company=demo)
    assert membership.status == "active"
    assert "hr_admin" in membership.roles
    assert not CompanyMembership.objects.filter(user=demo_hr, company=vdtc).exists()


def test_hr_admin_finishes_setup_then_publishes_and_the_careers_link_lists_the_job(
    api, anon_api, demo, demo_hr, tech_admin, make_user
):
    setup_checklist(api(tech_admin), DEMO["slug"])
    department = Department.objects.filter(company=demo, status="active").first()
    hm = make_user(company=demo, roles=["hiring_manager"], departments=[department])
    recruiter = make_user(company=demo, roles=["recruiter"])
    panel = [make_user(company=demo, roles=["panel_member"]) for _ in range(2)]
    ids = build_ready_job(
        api, company=demo, department=department, hm=hm, hr=demo_hr,
        recruiter=recruiter, panel_users=panel,
    )  # fmt: skip
    body = publish_ready_job(
        api, company=demo, hr=demo_hr, recruiter=recruiter, job_id=ids["job_id"]
    )
    assert body["state"] == "published"

    listed = ok(anon_api.get(f"/api/v1/public/companies/{DEMO['slug']}/jobs"))["results"]
    assert ids["job_id"] in [row["id"] for row in listed]
    assert ok(api(demo_hr).get(f"{base(DEMO['slug'])}/setup-status"))["complete"] is True
