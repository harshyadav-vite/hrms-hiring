"""A move into a custom stage takes the same locks as the stage and template services, so it cannot
race a deactivation of that stage or a template edit that drops it (U23 review M1)."""

import threading
import time

import pytest
from django.db import connection, transaction

from apps.applications.factories import ApplicationFactory
from apps.applications.kernel import move_stage
from apps.jobs.factories import JobPostFactory
from apps.stages.factories import PipelineStageFactory, make_template
from apps.stages.services.stages import deactivate_stage
from apps.stages.services.templates import update_template
from core.errors import StateNotAllowed

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def setup(company, department, hr_admin, ctx_for):
    stage = PipelineStageFactory(company=company)
    template = make_template(company, stage)
    job = JobPostFactory(company=company, state="published", requisition__department=department)
    app = ApplicationFactory(job_post=job, stage="applied")
    return stage, template, app, ctx_for(hr_admin, company)


def _run_while_a_move_is_uncommitted(setup, action):
    """Move into the custom stage and keep the transaction open while ``action`` runs in another
    connection. The action must block until the move commits, then see the moved application."""
    stage, template, app, ctx = setup
    outcome: dict = {}

    def worker():
        try:
            action(ctx, stage, template)
            outcome["result"] = "ok"
        except StateNotAllowed:
            outcome["result"] = "refused"
        finally:
            connection.close()

    thread = threading.Thread(target=worker)
    with transaction.atomic():
        move_stage(application=app, to_stage=f"custom:{stage.pk}", source="manual", ctx=ctx)
        thread.start()
        time.sleep(1.0)
        blocked = thread.is_alive()  # waiting on our row lock, not racing past it
    thread.join(timeout=20)
    return blocked, outcome


def test_deactivating_the_stage_waits_for_a_move_into_it_and_is_then_refused(setup):
    blocked, outcome = _run_while_a_move_is_uncommitted(
        setup, lambda ctx, stage, template: deactivate_stage(ctx, stage.pk)
    )
    assert blocked
    assert outcome == {"result": "refused"}
    stage = setup[0]
    stage.refresh_from_db()
    assert stage.active


def test_a_template_edit_dropping_the_stage_waits_for_the_move_and_is_then_refused(setup):
    blocked, outcome = _run_while_a_move_is_uncommitted(
        setup,
        lambda ctx, stage, template: update_template(
            ctx, template.pk, {"entries": ["applied", "screening", "shortlisted"]}
        ),
    )
    assert blocked
    assert outcome == {"result": "refused"}
