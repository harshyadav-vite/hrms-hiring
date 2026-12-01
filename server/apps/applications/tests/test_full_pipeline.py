"""The ``full_pipeline`` fixture and a walk through the whole machine."""

import pytest

from apps.applications.kernel import move_stage
from apps.applications.models import CLOSED_STAGES, StageMove
from apps.applications.pipeline import STAGE_CHOICES
from apps.applications.scoping import get_application_for, visible_applications
from apps.interviews.kernel import latest_decision
from apps.jobs.scoping import visible_jobs

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("stage", STAGE_CHOICES)
def test_full_pipeline_builds_a_consistent_application_at_every_stage(full_pipeline, stage):
    p = full_pipeline(stage)
    app = p.application
    app.refresh_from_db()
    expected = f"custom:{p.custom_stage.pk}" if stage == "custom" else stage
    assert app.stage == expected and app.is_open == (expected not in CLOSED_STAGES)
    assert app.company_id == p.company.pk == p.job.company_id
    assert p.job.state == "published" and p.job.panel.count() == 2
    assert p.form_version.used and p.assessment and p.checklist and p.offer_template
    assert (p.interview is not None) == (
        stage in ("interview", "documents", "offer", "hired", "offer_declined")
    )
    assert (p.decision is not None) == (stage in ("documents", "offer", "hired", "offer_declined"))
    assert (p.offer_letter is not None) == (stage in ("offer", "hired", "offer_declined"))
    assert (p.hiring_record is not None) == (stage == "hired")
    if p.decision is not None:
        assert latest_decision(app.pk, round_no=1) == p.decision
    if stage == "documents":
        assert p.document_request.state == "sent"
    if stage in ("offer", "hired", "offer_declined"):
        assert p.document_request.state == "verified"
    if stage == "hired":
        assert p.job.hired_count == 1 and p.offer_letter.state == "accepted"
    if stage == "rejected":
        assert app.stage_before_rejection == "screening"


def test_every_stage_builds_one_job_with_all_stages(full_pipeline):
    result = full_pipeline.every_stage()
    assert set(result.by_stage) == set(STAGE_CHOICES)
    assert len({ns.application.job_post_id for ns in result.by_stage.values()}) == 1
    ctx = result.first.ctx(result.first.recruiter)
    assert visible_applications(ctx).count() == len(STAGE_CHOICES)
    assert visible_jobs(ctx).count() == 1


def test_scoping_works_on_the_fixture(full_pipeline):
    p = full_pipeline("interview")
    panel_ctx = p.ctx(p.panel[0])
    assert get_application_for(panel_ctx, p.application.pk, need="applications.read_panel")
    hm_ctx = p.ctx(p.hiring_manager)
    assert get_application_for(hm_ctx, p.application.pk, need="applications.read")


def test_walk_through_the_whole_machine_with_move_stage(full_pipeline):
    p = full_pipeline("applied")
    ctx = p.ctx(p.hr)
    app = p.application
    steps = [
        ("screening", "manual"),
        ("shortlisted", "manual"),
        ("interview", "interviews.schedule"),
        ("documents", "documents.request"),
        ("offer", "offers.release"),
        ("documents", "offers.withdraw"),
        ("offer", "offers.release"),
        ("hired", "offers.accept"),
    ]
    for to_stage, source in steps:
        move_stage(application=app, to_stage=to_stage, source=source, ctx=ctx)
    app.refresh_from_db()
    assert app.stage == "hired" and app.is_open is False
    assert [
        m.to_stage for m in StageMove.objects.filter(application=app).order_by("created_at", "id")
    ] == [s for s, _ in steps]
    p.job.refresh_from_db()
    assert p.job.hired_count == 1
