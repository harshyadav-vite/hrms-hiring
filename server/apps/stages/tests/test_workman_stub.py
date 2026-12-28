"""The "Standard pipeline" and "Workman onboarding pipeline" templates: the second adds a stub step
after Hired, set from the backend only (U78)."""

from io import StringIO

import pytest
from django.core.management import call_command

from apps.jobs.factories import build_scoping_world
from apps.stages.company_init import copy_stages
from apps.stages.factories import PipelineStageFactory, make_template
from apps.stages.models import StageTemplate
from apps.stages.selectors import entries_of
from apps.stages.services.templates import (
    STANDARD_TEMPLATE_NAME,
    WORKMAN_TEMPLATE_NAME,
    seed_pipeline_pair,
)
from core.models import Event
from core.tenancy import system_context

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc"
STUB = [{"key": "workman_onboarding", "label": "Workman onboarding", "status": "under_development"}]


@pytest.fixture
def world(company):
    return build_scoping_world(company)


def seed(company):
    """Seed both templates; return ``(workman, created)``."""
    return seed_pipeline_pair(system_context(company, source="system"))[1]


def test_seed_creates_standard_and_workman_templates_without_touching_the_default(company):
    demo = make_template(company, PipelineStageFactory(company=company), name="Demo pipeline")
    (standard, made_standard), (template, created) = seed_pipeline_pair(
        system_context(company, source="system")
    )
    assert made_standard and standard.name == STANDARD_TEMPLATE_NAME
    assert not standard.workman_onboarding and not standard.is_default
    assert created and template.name == WORKMAN_TEMPLATE_NAME
    assert template.workman_onboarding and not template.is_default
    for t in (standard, template):
        assert entries_of(t) == ["applied", "screening", "shortlisted"]
    demo.refresh_from_db()
    assert demo.is_default and not demo.workman_onboarding
    assert Event.objects.filter(event_type="stages.template.created").exists()


def test_a_company_without_templates_gets_standard_as_its_default(company):
    seed(company)
    default = StageTemplate.objects.get(company=company, is_default=True)
    assert default.name == STANDARD_TEMPLATE_NAME


def test_seed_is_idempotent_and_switches_on_a_same_named_template(company):
    make_template(company, name="workman ONBOARDING pipeline", default=True)
    template, created = seed(company)
    assert not created and template.workman_onboarding
    again, created_again = seed(company)
    assert not created_again and again.pk == template.pk
    assert StageTemplate.objects.filter(company=company).count() == 2  # plus Standard


def test_command_seeds_every_active_company(company, other_company):
    out = StringIO()
    call_command("seed_pipeline_templates", stdout=out)
    for c in (company, other_company):
        assert StageTemplate.objects.get(company=c, name=WORKMAN_TEMPLATE_NAME).workman_onboarding
        assert not StageTemplate.objects.get(
            company=c, name=STANDARD_TEMPLATE_NAME
        ).workman_onboarding
    call_command("seed_pipeline_templates", "--company", company.slug, stdout=out)
    assert f"{company.slug}: exists" in out.getvalue()


def test_template_list_and_board_show_the_stub_step_only_for_that_template(api, world):
    make_template(world.company, name="Demo pipeline")  # the default; jobs use it unless they pick
    template, _ = seed(world.company)
    client = api(world.hr)
    rows = {r["name"]: r for r in client.get(f"{BASE}/stage-templates").json()["results"]}
    assert rows[WORKMAN_TEMPLATE_NAME]["postHireSteps"] == STUB
    assert all(r["postHireSteps"] == [] for n, r in rows.items() if n != WORKMAN_TEMPLATE_NAME)
    assert STANDARD_TEMPLATE_NAME in rows

    url = f"{BASE}/jobs/{world.j1.pk}/pipeline-columns"
    body = client.get(url).json()
    assert body["postHireSteps"] == [] and body["columns"][-1]["stage"] == "hired"

    resp = client.put(
        f"{BASE}/jobs/{world.j1.pk}/stage-template",
        {"stageTemplateId": str(template.pk)},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    body = client.get(url).json()
    assert body["postHireSteps"] == STUB
    assert body["columns"][-1]["stage"] == "hired"  # no column a card could be moved into

    board = client.get(f"{BASE}/applications/board/{world.j1.pk}").json()
    assert board["postHireSteps"] == STUB and board["columns"][-1]["stage"] == "hired"


def test_the_template_api_cannot_switch_the_flag(api, world):
    client = api(world.hr)
    resp = client.post(
        f"{BASE}/stage-templates",
        {
            "name": "Sneaky",
            "entries": ["applied", "screening", "shortlisted"],
            "workmanOnboarding": True,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.content
    assert not StageTemplate.objects.get(company=world.company, name="Sneaky").workman_onboarding

    template, _ = seed(world.company)
    resp = client.patch(
        f"{BASE}/stage-templates/{template.pk}",
        {"name": "Workman joiners", "workmanOnboarding": False},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    template.refresh_from_db()
    assert template.name == "Workman joiners" and template.workman_onboarding


def test_copying_stages_to_a_new_company_keeps_the_flag(company, other_company):
    seed(company)
    copy_stages(company, other_company)
    assert StageTemplate.objects.get(
        company=other_company, name=WORKMAN_TEMPLATE_NAME
    ).workman_onboarding
