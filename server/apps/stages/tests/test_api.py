"""Custom stages, stage templates, job assignment, the move check and pipeline columns (U23 C1)."""

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.kernel import move_stage
from apps.applications.models import Application
from apps.jobs.factories import JobPostFactory, build_scoping_world
from apps.stages.factories import PipelineStageFactory, make_template
from apps.stages.models import PipelineStage, StageTemplate
from apps.stages.selectors import entries_of, job_stage_keys
from core.errors import Conflict
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc"


def key(stage):
    return f"custom:{stage.pk}"


def post(client, path, data=None, **extra):
    return client.post(f"{BASE}/{path}", data or {}, format="json", **extra)


@pytest.fixture
def world(company):
    w = build_scoping_world(company)
    w.s1 = PipelineStageFactory(company=company, name="Phone screen", position=0)
    w.s2 = PipelineStageFactory(company=company, name="Assignment", position=1)
    return w


# --- permissions ------------------------------------------------------------------------------


def test_stage_and_template_permission_matrix(
    hr_admin, recruiter, hiring_manager, panel_user, outsider
):
    for path in ("stages", "stage-templates"):
        assert_permission_matrix(
            f"{BASE}/{path}",
            "get",
            allowed=[hr_admin, recruiter, hiring_manager],
            denied=[panel_user, outsider],
        )
        assert_permission_matrix(
            f"{BASE}/{path}",
            "post",
            allowed=[hr_admin],
            denied=[recruiter, hiring_manager, panel_user, outsider],
            data_factory=lambda u: {"name": "Probe", "entries": ["applied"]},
        )


def test_other_company_cannot_touch_stages_or_templates(api, outsider, company, world):
    template = make_template(company, world.s1)
    client = api(outsider)
    for method, url, data in (
        ("get", f"{BASE}/stages", None),
        ("post", f"{BASE}/stages", {"name": "x"}),
        ("patch", f"{BASE}/stages/{world.s1.pk}", {"name": "y"}),
        ("post", f"{BASE}/stages/{world.s1.pk}/deactivate", {}),
        ("get", f"{BASE}/stage-templates", None),
        ("patch", f"{BASE}/stage-templates/{template.pk}", {"name": "y"}),
        ("put", f"{BASE}/jobs/{world.j1.pk}/stage-template", {"stageTemplateId": None}),
        ("get", f"{BASE}/jobs/{world.j1.pk}/pipeline-columns", None),
    ):
        assert_other_company_denied(client, method, url, data)


def test_another_companys_stage_or_template_id_is_404(api, hr_admin, other_company):
    foreign_stage = PipelineStageFactory(company=other_company)
    foreign_template = make_template(other_company, foreign_stage)
    client = api(hr_admin)
    assert_problem(
        client.patch(f"{BASE}/stages/{foreign_stage.pk}", {"name": "z"}, format="json"),
        404,
        "NOT_FOUND",
    )
    assert_problem(post(client, f"stages/{foreign_stage.pk}/deactivate"), 404, "NOT_FOUND")
    assert_problem(
        client.patch(f"{BASE}/stage-templates/{foreign_template.pk}", {"name": "z"}, format="json"),
        404,
        "NOT_FOUND",
    )


# --- stages -----------------------------------------------------------------------------------


def test_create_stage_defaults_and_event(api, hr_admin, company):
    resp = post(api(hr_admin), "stages", {"name": "  Phone   screen "})
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["name"] == "Phone screen" and body["candidateLabel"] == "Under review"
    assert body["active"] is True and body["key"] == f"custom:{body['id']}"
    stage = PipelineStage.objects.get(pk=body["id"])
    assert_event("stages.stage.created", subject=stage)


def test_a_new_stage_joins_the_default_template_so_it_can_be_used_at_once(api, hr_admin, company):
    default = make_template(company, default=True)
    other = make_template(company, default=False, name="Other")
    resp = post(api(hr_admin), "stages", {"name": "Case study"})
    assert resp.status_code == 201, resp.content
    new_key = resp.json()["key"]
    assert entries_of(StageTemplate.objects.get(pk=default.pk)) == [
        "applied",
        "screening",
        "shortlisted",
        new_key,
    ]
    assert new_key not in entries_of(StageTemplate.objects.get(pk=other.pk))
    stage = PipelineStage.objects.get(pk=resp.json()["id"])
    event = Event.objects.get(event_type="stages.stage.created", subject_id=stage.pk)
    assert event.payload["added_to_default_template"] is True
    assert_event("stages.template.updated", subject=default)
    # a second stage goes after the first
    second = post(api(hr_admin), "stages", {"name": "Reference call"}).json()["key"]
    assert entries_of(StageTemplate.objects.get(pk=default.pk))[-2:] == [new_key, second]


def test_a_new_stage_without_a_default_template_changes_no_template(api, hr_admin, company):
    resp = post(api(hr_admin), "stages", {"name": "Case study"})
    assert resp.status_code == 201
    assert StageTemplate.objects.filter(company=company).count() == 0
    event = Event.objects.get(event_type="stages.stage.created", subject_id=resp.json()["id"])
    assert event.payload["added_to_default_template"] is False


def test_create_stage_twice_is_a_conflict_even_in_another_case(api, hr_admin):
    client = api(hr_admin)
    assert post(client, "stages", {"name": "Phone screen"}).status_code == 201
    again = post(client, "stages", {"name": "phone SCREEN"})
    assert_problem(again, 409, "CONFLICT")
    assert PipelineStage.objects.count() == 1


def test_same_stage_name_is_fine_in_another_company(api, hr_admin, other_company):
    PipelineStageFactory(company=other_company, name="Phone screen")
    assert post(api(hr_admin), "stages", {"name": "Phone screen"}).status_code == 201


def test_create_stage_validates_name_and_label(api, hr_admin):
    client = api(hr_admin)
    assert_problem(post(client, "stages", {"name": "  "}), 400, "VALIDATION_ERROR")
    body = assert_problem(
        post(client, "stages", {"name": "x" * 121, "candidateLabel": ""}), 400, "VALIDATION_ERROR"
    )
    assert "name" in body["fieldErrors"]


def test_create_replay_with_the_same_key_creates_one(api, hr_admin):
    client = api(hr_admin)
    a = post(client, "stages", {"name": "Once"}, HTTP_IDEMPOTENCY_KEY="u23-stage-0001")
    b = post(client, "stages", {"name": "Once"}, HTTP_IDEMPOTENCY_KEY="u23-stage-0001")
    assert a.status_code == b.status_code == 201
    assert b["Idempotent-Replay"] == "true"
    assert PipelineStage.objects.filter(name="Once").count() == 1


def test_edit_stage_logs_before_after_and_checks_stale_writes(api, hr_admin, world):
    client = api(hr_admin)
    url = f"{BASE}/stages/{world.s1.pk}"
    resp = client.patch(
        url, {"name": "Call", "candidateLabel": "Being assessed", "position": 4}, format="json"
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["candidateLabel"] == "Being assessed"
    event = Event.objects.get(event_type="stages.stage.updated", subject_id=world.s1.pk)
    assert event.payload["before"]["name"] == "Phone screen"
    assert event.payload["after"]["name"] == "Call"
    stale = client.patch(
        url, {"name": "Late", "expectedUpdatedAt": "2020-01-01T00:00:00Z"}, format="json"
    )
    assert_problem(stale, 409, "STALE_WRITE")
    clash = client.patch(url, {"name": "assignment"}, format="json")
    assert_problem(clash, 409, "CONFLICT")


def test_deactivate_twice_is_state_not_allowed_and_activate_brings_it_back(api, hr_admin, world):
    client = api(hr_admin)
    assert post(client, f"stages/{world.s1.pk}/deactivate").status_code == 200
    assert_problem(post(client, f"stages/{world.s1.pk}/deactivate"), 409, "STATE_NOT_ALLOWED")
    assert Event.objects.filter(event_type="stages.stage.deactivated").count() == 1
    assert post(client, f"stages/{world.s1.pk}/activate").status_code == 200
    assert_problem(post(client, f"stages/{world.s1.pk}/activate"), 409, "STATE_NOT_ALLOWED")


def test_deactivating_a_stage_with_open_applications_is_refused(api, hr_admin, world):
    ApplicationFactory(job_post=world.j1, stage=key(world.s1))
    resp = post(api(hr_admin), f"stages/{world.s1.pk}/deactivate")
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    world.s1.refresh_from_db()
    assert world.s1.active is True


def test_closed_applications_do_not_block_deactivation(api, hr_admin, world):
    app = ApplicationFactory(job_post=world.j1, stage="rejected")
    Application.objects.filter(pk=app.pk).update(stage_before_rejection=key(world.s1))
    assert post(api(hr_admin), f"stages/{world.s1.pk}/deactivate").status_code == 200


def test_list_stages_has_open_counts(api, recruiter, world):
    ApplicationFactory(job_post=world.j1, stage=key(world.s1))
    rows = api(recruiter).get(f"{BASE}/stages").json()["results"]
    by_name = {r["name"]: r for r in rows}
    assert by_name["Phone screen"]["openApplications"] == 1
    assert by_name["Assignment"]["openApplications"] == 0
    assert [r["name"] for r in rows] == ["Phone screen", "Assignment"]


# --- templates --------------------------------------------------------------------------------


def make(client, name, entries, **extra):
    return post(client, "stage-templates", {"name": name, "entries": entries, **extra})


def test_first_template_is_the_default_and_entries_round_trip(api, hr_admin, world):
    client = api(hr_admin)
    entries = ["applied", key(world.s1), "screening", key(world.s2), "shortlisted"]
    resp = make(client, "Standard", entries)
    assert resp.status_code == 201, resp.content
    assert resp.json()["entries"] == entries and resp.json()["isDefault"] is True
    after_shortlist = ["applied", "screening", "shortlisted", key(world.s1)]
    second = make(client, "Late", after_shortlist)
    assert second.status_code == 201 and second.json()["isDefault"] is False
    assert second.json()["entries"] == after_shortlist  # custom stages may follow Shortlisted (H01)
    listing = client.get(f"{BASE}/stage-templates").json()["results"]
    assert [t["name"] for t in listing] == ["Standard", "Late"]
    assert_event("stages.template.created", count=2)


@pytest.mark.parametrize(
    "entries",
    [
        [],
        ["screening", "applied", "shortlisted"],  # must start with applied
        ["applied", "shortlisted", "screening"],  # core order kept
        ["applied", "screening"],  # core stage missing
        ["applied", "screening", "screening", "shortlisted"],
        [
            "applied",
            "screening",
            "shortlisted",
            "interview",
        ],  # nothing after Shortlisted but custom
        ["applied", "screening", "shortlisted", "hired"],
        ["applied", "screening", "shortlisted", "custom:not-a-uuid"],
        ["applied", "screening", "shortlisted", "custom:00000000-0000-7000-8000-0000000000aa"],
    ],
)
def test_invalid_entries_are_refused_with_a_field_error(api, hr_admin, entries):
    body = assert_problem(make(api(hr_admin), "Bad", entries), 400, "VALIDATION_ERROR")
    assert body["fieldErrors"]["entries"]
    assert StageTemplate.objects.count() == 0


def test_other_company_inactive_and_duplicate_custom_entries_are_refused(
    api, hr_admin, world, other_company
):
    client = api(hr_admin)
    foreign = PipelineStageFactory(company=other_company)
    off = PipelineStageFactory(company=world.company, active=False)
    base = ["applied", "screening", "shortlisted"]
    for extra in ([key(foreign)], [key(off)], [key(world.s1), key(world.s1)]):
        assert_problem(make(client, "Bad", [*base, *extra]), 400, "VALIDATION_ERROR")
    assert StageTemplate.objects.count() == 0


def test_template_name_is_unique_per_company(api, hr_admin, other_company):
    client = api(hr_admin)
    core = ["applied", "screening", "shortlisted"]
    assert make(client, "Standard", core).status_code == 201
    assert_problem(make(client, "standard", core), 409, "CONFLICT")
    make_template(other_company, name="Other", default=True)  # other company is independent


def test_exactly_one_default_and_it_cannot_be_unset(api, hr_admin):
    client = api(hr_admin)
    core = ["applied", "screening", "shortlisted"]
    a = make(client, "A", core).json()
    b = make(client, "B", core).json()
    assert a["isDefault"] and not b["isDefault"]
    switched = client.patch(f"{BASE}/stage-templates/{b['id']}", {"isDefault": True}, format="json")
    assert switched.status_code == 200 and switched.json()["isDefault"] is True
    assert list(StageTemplate.objects.filter(is_default=True).values_list("name", flat=True)) == [
        "B"
    ]
    unset = client.patch(f"{BASE}/stage-templates/{b['id']}", {"isDefault": False}, format="json")
    assert_problem(unset, 409, "STATE_NOT_ALLOWED")
    third = make(client, "C", core, isDefault=True).json()
    assert third["isDefault"] and StageTemplate.objects.filter(is_default=True).count() == 1


def test_editing_a_template_reorders_and_logs_before_after(api, hr_admin, world):
    client = api(hr_admin)
    created = make(client, "Std", ["applied", key(world.s1), "screening", "shortlisted"]).json()
    new = ["applied", "screening", key(world.s2), key(world.s1), "shortlisted"]
    resp = client.patch(
        f"{BASE}/stage-templates/{created['id']}", {"entries": new, "name": "Std 2"}, format="json"
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["entries"] == new and resp.json()["name"] == "Std 2"
    event = Event.objects.get(event_type="stages.template.updated")
    assert event.payload["before"]["name"] == "Std"
    assert event.payload["after"]["entries"] == new
    same = client.patch(f"{BASE}/stage-templates/{created['id']}", {"entries": new}, format="json")
    assert same.status_code == 200
    assert Event.objects.filter(event_type="stages.template.updated").count() == 1  # no change


def test_removing_a_stage_that_open_applications_occupy_is_refused(api, hr_admin, world):
    client = api(hr_admin)
    created = make(client, "Std", ["applied", key(world.s1), "screening", "shortlisted"]).json()
    ApplicationFactory(job_post=world.j1, stage=key(world.s1))  # j1 uses the default
    resp = client.patch(
        f"{BASE}/stage-templates/{created['id']}",
        {"entries": ["applied", "screening", "shortlisted"]},
        format="json",
    )
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert key(world.s1) in entries_of(StageTemplate.objects.get(pk=created["id"]))


def test_switching_the_default_is_refused_while_a_job_on_it_would_lose_a_stage(
    api, hr_admin, world
):
    client = api(hr_admin)
    with_stage = make(client, "With", ["applied", key(world.s1), "screening", "shortlisted"]).json()
    plain = make(client, "Plain", ["applied", "screening", "shortlisted"]).json()
    assert with_stage["isDefault"]
    ApplicationFactory(job_post=world.j1, stage=key(world.s1))
    resp = client.patch(f"{BASE}/stage-templates/{plain['id']}", {"isDefault": True}, format="json")
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")
    assert StageTemplate.objects.get(pk=with_stage["id"]).is_default


# --- assigning a template to a job ------------------------------------------------------------


def assign(client, job, template_id, **extra):
    return client.put(
        f"{BASE}/jobs/{job.pk}/stage-template",
        {"stageTemplateId": str(template_id) if template_id else None},
        format="json",
        **extra,
    )


def test_assign_template_sets_it_logs_it_and_a_replay_is_a_no_op(api, hr_admin, world):
    template = make_template(world.company, world.s1, default=False)
    client = api(hr_admin)
    resp = assign(client, world.j1, template.pk)
    assert resp.status_code == 200, resp.content
    assert resp.json()["stageTemplateId"] == str(template.pk)
    world.j1.refresh_from_db()
    assert world.j1.stage_template_id == template.pk
    assert_event("stages.job.template_changed", subject=world.j1)
    again = assign(client, world.j1, template.pk)
    assert again.status_code == 200
    assert Event.objects.filter(event_type="stages.job.template_changed").count() == 1
    cleared = assign(client, world.j1, None)
    assert cleared.status_code == 200 and cleared.json()["stageTemplateId"] is None


def test_assign_replay_with_the_same_idempotency_key(api, hr_admin, world):
    template = make_template(world.company, world.s1, default=False)
    client = api(hr_admin)
    a = assign(client, world.j1, template.pk, HTTP_IDEMPOTENCY_KEY="u23-assign-0001")
    b = assign(client, world.j1, template.pk, HTTP_IDEMPOTENCY_KEY="u23-assign-0001")
    assert a.status_code == b.status_code == 200 and b["Idempotent-Replay"] == "true"


def test_assign_another_companys_template_is_404(api, hr_admin, world, other_company):
    foreign = make_template(other_company, default=False)
    assert_problem(assign(api(hr_admin), world.j1, foreign.pk), 404, "NOT_FOUND")


def test_assign_permissions(api, world, hr_admin):
    template = make_template(world.company, default=False)
    url = f"{BASE}/jobs/{world.j1.pk}/stage-template"
    body = {"stageTemplateId": str(template.pk)}
    assert_permission_matrix(
        url,
        "put",
        allowed=[world.hr, world.rec, world.hm],
        denied=[world.panel_user, world.nobody],
        data_factory=lambda u: body,
    )
    # a hiring manager outside the department does not see the job at all
    assert_problem(
        api(world.hm).put(f"{BASE}/jobs/{world.j2.pk}/stage-template", body, format="json"),
        404,
        "NOT_FOUND",
    )


def test_assign_is_refused_while_open_applications_sit_in_a_stage_the_new_template_lacks(
    api, hr_admin, world
):
    with_stage = make_template(world.company, world.s1, default=False)
    plain = make_template(world.company, default=False)
    client = api(hr_admin)
    assert assign(client, world.j1, with_stage.pk).status_code == 200
    app = ApplicationFactory(job_post=world.j1, stage=key(world.s1))
    assert_problem(assign(client, world.j1, plain.pk), 409, "STATE_NOT_ALLOWED")
    world.j1.refresh_from_db()
    assert world.j1.stage_template_id == with_stage.pk
    # once the candidate is out of that stage the change goes through
    Application.objects.filter(pk=app.pk).update(stage="screening")
    assert assign(client, world.j1, plain.pk).status_code == 200


def test_assign_is_refused_on_a_closed_job(api, hr_admin, world):
    template = make_template(world.company, default=False)
    job = JobPostFactory(company=world.company, state="closed")
    assert_problem(assign(api(hr_admin), job, template.pk), 409, "STATE_NOT_ALLOWED")


# --- the move check in the kernel -------------------------------------------------------------


def test_move_into_a_custom_stage_needs_it_in_the_jobs_template(world, ctx_for):
    ctx = ctx_for(world.hr, world.company)
    app = ApplicationFactory(job_post=world.j1, stage="applied")
    with pytest.raises(Conflict) as caught:
        move_stage(application=app, to_stage=key(world.s1), source="manual", ctx=ctx)
    assert caught.value.code == "STAGE_TRANSITION_NOT_ALLOWED"
    # in the company default -> allowed for a job without its own template
    make_template(world.company, world.s1)
    move_stage(application=app, to_stage=key(world.s1), source="manual", ctx=ctx)
    assert app.stage == key(world.s1)


def test_a_jobs_own_template_wins_over_the_default(world, ctx_for):
    ctx = ctx_for(world.hr, world.company)
    make_template(world.company, world.s1)  # default has s1
    own = make_template(world.company, world.s2, default=False)
    world.j1.stage_template = own
    world.j1.save()
    app = ApplicationFactory(job_post=world.j1, stage="applied")
    with pytest.raises(Conflict):
        move_stage(application=app, to_stage=key(world.s1), source="manual", ctx=ctx)
    move_stage(application=app, to_stage=key(world.s2), source="manual", ctx=ctx)
    other = ApplicationFactory(job_post=world.j2, stage="applied")  # uses the default
    move_stage(application=other, to_stage=key(world.s1), source="manual", ctx=ctx)


def test_a_switched_off_stage_is_refused_even_if_in_the_template(world, ctx_for):
    ctx = ctx_for(world.hr, world.company)
    make_template(world.company, world.s1)
    PipelineStage.objects.filter(pk=world.s1.pk).update(active=False)
    app = ApplicationFactory(job_post=world.j1, stage="applied")
    with pytest.raises(Conflict):
        move_stage(application=app, to_stage=key(world.s1), source="manual", ctx=ctx)


def test_the_api_move_refuses_a_stage_outside_the_pipeline(api, world):
    resp = post(api(world.hr), f"applications/{world.a1.pk}/move", {"toStage": key(world.s1)})
    assert_problem(resp, 409, "STAGE_TRANSITION_NOT_ALLOWED")
    make_template(world.company, world.s1)
    ok = post(api(world.hr), f"applications/{world.a1.pk}/move", {"toStage": key(world.s1)})
    assert ok.status_code == 200 and ok.json()["stageLabel"] == "Phone screen"


def test_core_moves_are_unchanged_by_templates(world, ctx_for):
    ctx = ctx_for(world.hr, world.company)
    app = ApplicationFactory(job_post=world.j1, stage="applied")
    for stage in ("screening", "shortlisted", "applied"):
        move_stage(application=app, to_stage=stage, source="manual", ctx=ctx)
    assert app.stage == "applied"


# --- pipeline columns and the board -----------------------------------------------------------


def columns(client, job):
    resp = client.get(f"{BASE}/jobs/{job.pk}/pipeline-columns")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_pipeline_columns_follow_the_template_order_with_counts(api, world):
    template = StageTemplate.objects.create(company=world.company, name="T", is_default=True)
    from apps.stages.models import StageTemplateItem

    StageTemplateItem.objects.create(template=template, stage=world.s1, position=1)
    StageTemplateItem.objects.create(template=template, stage=world.s2, position=3)
    ApplicationFactory(job_post=world.j1, stage=key(world.s2))
    ApplicationFactory(job_post=world.j1, stage="screening")
    body = columns(api(world.rec), world.j1)
    assert [c["stage"] for c in body["columns"]] == [
        "applied",
        key(world.s1),
        "screening",
        key(world.s2),
        "shortlisted",
        "interview",
        "documents",
        "offer",
        "hired",
    ]
    assert [c["movable"] for c in body["columns"]] == [True] * 5 + [False] * 4
    counts = {c["stage"]: c["count"] for c in body["columns"]}
    assert counts[key(world.s2)] == 1 and counts["screening"] == 1 and counts["applied"] == 1
    kinds = {c["stage"]: c["kind"] for c in body["columns"]}
    assert kinds[key(world.s1)] == "custom" and kinds["applied"] == "core"
    assert body["templateName"] == "T" and body["usesDefault"] is True
    assert [c["stage"] for c in body["closed"]] == ["rejected", "withdrawn", "offer_declined"]


def test_pipeline_columns_without_any_template_are_the_core_stages(api, world):
    body = columns(api(world.hr), world.j1)
    assert [c["stage"] for c in body["columns"][:3]] == ["applied", "screening", "shortlisted"]
    assert body["templateId"] is None
    assert job_stage_keys(world.j1) == ["applied", "screening", "shortlisted"]


def test_pipeline_columns_scoping(api, world):
    assert_other = api(world.hm)
    assert columns(assert_other, world.j1)  # own department
    assert_problem(
        assert_other.get(f"{BASE}/jobs/{world.j2.pk}/pipeline-columns"), 404, "NOT_FOUND"
    )
    panel = api(world.panel_user)
    body = columns(panel, world.jp)  # panel job: only the application with a live interview counts
    assert sum(c["count"] for c in body["columns"]) == 1
    assert_problem(panel.get(f"{BASE}/jobs/{world.j1.pk}/pipeline-columns"), 404, "NOT_FOUND")
    assert_problem(
        api(world.nobody).get(f"{BASE}/jobs/{world.j1.pk}/pipeline-columns"), 404, "NOT_FOUND"
    )


def test_a_restored_application_in_a_stage_left_out_of_the_template_still_has_a_column(api, world):
    ApplicationFactory(job_post=world.j1, stage=key(world.s1))
    body = columns(api(world.hr), world.j1)
    stages = [c["stage"] for c in body["columns"]]
    assert key(world.s1) in stages and stages.index(key(world.s1)) == 3


def test_the_board_uses_the_jobs_template(api, world):
    make_template(world.company, world.s2)
    ApplicationFactory(job_post=world.j1, stage=key(world.s2))
    board = api(world.hr).get(f"{BASE}/applications/board/{world.j1.pk}").json()
    stages = [c["stage"] for c in board["columns"]]
    assert stages[:5] == ["applied", key(world.s2), "screening", "shortlisted", "interview"]
    column = next(c for c in board["columns"] if c["stage"] == key(world.s2))
    assert column["count"] == 1 and column["movable"] is True and len(column["cards"]) == 1
