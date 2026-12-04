"""Moves, reject (+ email), restore and their bulk versions (U16 C2)."""

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.models import StageMove
from apps.applications.tests.conftest import BASE
from apps.companies.models import SenderAddress
from apps.requisitions.factories import RejectionReasonFactory
from apps.stages.factories import PipelineStageFactory, make_template
from core.models import Event
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def post(client, path, data=None, **extra):
    return client.post(f"{BASE}/{path}", data or {}, format="json", **extra)


def stage_of(application):
    application.refresh_from_db()
    return application.stage


# --- single move -----------------------------------------------------------------------------


def test_move_changes_the_stage_through_the_kernel_and_logs_it(w, api):
    resp = post(api(w.rec), f"applications/{w.a1.pk}/move", {"toStage": "screening"})
    assert resp.status_code == 200, resp.content
    assert resp.json()["stage"] == "screening" and resp.json()["stageLabel"] == "Screening"
    move = StageMove.objects.filter(application=w.a1).latest("created_at")
    assert (move.from_stage, move.to_stage, move.source) == ("applied", "screening", "manual")
    assert Event.objects.filter(event_type="applications.application.stage_changed").count() == 1


def test_move_runs_twice_the_second_is_already_in_stage(w, api):
    client = api(w.hr)
    assert (
        post(client, f"applications/{w.a1.pk}/move", {"toStage": "shortlisted"}).status_code == 200
    )
    count = StageMove.objects.filter(application=w.a1).count()
    again = post(client, f"applications/{w.a1.pk}/move", {"toStage": "shortlisted"})
    assert_problem(again, 409, "ALREADY_IN_STAGE")
    assert StageMove.objects.filter(application=w.a1).count() == count


def test_move_replay_with_the_same_key_returns_the_stored_answer(w, api):
    client = api(w.hr)
    url = f"applications/{w.a1.pk}/move"
    first = post(client, url, {"toStage": "screening"}, HTTP_IDEMPOTENCY_KEY="move-key-0001")
    second = post(client, url, {"toStage": "screening"}, HTTP_IDEMPOTENCY_KEY="move-key-0001")
    assert first.status_code == second.status_code == 200
    assert second["Idempotent-Replay"] == "true"
    assert StageMove.objects.filter(application=w.a1, to_stage="screening").count() == 1


@pytest.mark.parametrize(
    "target", ["interview", "documents", "offer", "hired", "rejected", "withdrawn", "nonsense"]
)
def test_move_refuses_targets_that_are_not_manual(w, api, target):
    resp = post(api(w.hr), f"applications/{w.a1.pk}/move", {"toStage": target})
    assert_problem(resp, 409, "STAGE_TRANSITION_NOT_ALLOWED")
    assert stage_of(w.a1) == "applied"


@pytest.mark.parametrize("stage", ["interview", "hired", "rejected", "withdrawn"])
def test_move_refuses_applications_past_screening(w, api, stage):
    application = ApplicationFactory(job_post=w.j1, stage=stage)
    resp = post(api(w.hr), f"applications/{application.pk}/move", {"toStage": "screening"})
    assert_problem(resp, 409, "STAGE_TRANSITION_NOT_ALLOWED")
    assert stage_of(application) == stage


def test_move_to_a_custom_stage_and_back(w, api):
    custom = PipelineStageFactory(company=w.company, name="Phone screen")
    make_template(w.company, custom)  # the default template: every job without its own uses it
    client = api(w.hr)
    resp = post(client, f"applications/{w.a1.pk}/move", {"toStage": f"custom:{custom.pk}"})
    assert resp.status_code == 200 and resp.json()["stageLabel"] == "Phone screen"
    assert post(client, f"applications/{w.a1.pk}/move", {"toStage": "applied"}).status_code == 200


def test_move_to_another_companys_custom_stage_is_refused(w, api, other_company):
    foreign_stage = PipelineStageFactory(company=other_company, name="Elsewhere")
    resp = post(
        api(w.hr), f"applications/{w.a1.pk}/move", {"toStage": f"custom:{foreign_stage.pk}"}
    )
    assert_problem(resp, 409, "STAGE_TRANSITION_NOT_ALLOWED")


def test_move_permissions(w, api, outsider, foreign):
    url = f"{BASE}/applications/{w.a1.pk}/move"
    assert_permission_matrix(
        url, "post", allowed=[w.hr, w.rec], denied=[w.hm, w.panel_user, w.nobody],
        data_factory=lambda u: {"toStage": "screening"},
    )  # fmt: skip
    assert_other_company_denied(api(outsider), "post", url, {"toStage": "screening"})
    assert_problem(
        post(api(w.hr), f"applications/{foreign.pk}/move", {"toStage": "screening"}),
        404,
        "NOT_FOUND",
    )


# --- reject ----------------------------------------------------------------------------------


def test_reject_with_a_reason_from_the_master_list(w, api):
    resp = post(
        api(w.rec),
        f"applications/{w.a1.pk}/reject",
        {"rejectionReasonId": str(w.reason.pk), "comment": "Short of two years"},
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["stage"] == "rejected" and body["isOpen"] is False
    assert body["rejection"]["reason"] == "Not enough experience"
    assert body["rejection"]["comment"].endswith("Short of two years")
    assert body["rejectionReason"]["id"] == str(w.reason.pk)
    w.a1.refresh_from_db()
    assert w.a1.stage_before_rejection == "applied"


def test_reject_runs_twice_the_second_is_refused_and_adds_no_move(w, api):
    client = api(w.hr)
    url = f"applications/{w.a1.pk}/reject"
    body = {"rejectionReasonId": str(w.reason.pk)}
    assert post(client, url, body).status_code == 200
    moves = StageMove.objects.filter(application=w.a1).count()
    assert_problem(post(client, url, body), 409, "STAGE_TRANSITION_NOT_ALLOWED")
    assert StageMove.objects.filter(application=w.a1).count() == moves


def test_reject_replay_with_the_same_key_sends_one_email(w, api, mail_outbox):
    client = api(w.hr)
    body = {"rejectionReasonId": str(w.reason.pk), "sendEmail": True}
    url = f"applications/{w.a1.pk}/reject"
    first = post(client, url, body, HTTP_IDEMPOTENCY_KEY="reject-key-001")
    second = post(client, url, body, HTTP_IDEMPOTENCY_KEY="reject-key-001")
    assert first.status_code == second.status_code == 200
    assert len(mail_outbox.for_type("rejection")) == 1


@pytest.mark.parametrize("stage", ["hired", "withdrawn", "offer_declined", "rejected"])
def test_reject_refused_from_a_closed_stage(w, api, stage):
    application = ApplicationFactory(job_post=w.j1, stage=stage)
    resp = post(
        api(w.hr), f"applications/{application.pk}/reject", {"rejectionReasonId": str(w.reason.pk)}
    )
    assert_problem(resp, 409, "STAGE_TRANSITION_NOT_ALLOWED")
    assert stage_of(application) == stage


@pytest.mark.parametrize(
    "stage", ["applied", "screening", "shortlisted", "interview", "documents", "offer"]
)
def test_reject_allowed_from_every_open_stage(w, api, stage):
    application = ApplicationFactory(job_post=w.j1, stage=stage)
    resp = post(
        api(w.hr), f"applications/{application.pk}/reject", {"rejectionReasonId": str(w.reason.pk)}
    )
    assert resp.status_code == 200, (stage, resp.content)


def test_reject_needs_an_active_reason_of_the_same_company(w, api, other_company):
    client = api(w.hr)
    url = f"applications/{w.a1.pk}/reject"
    foreign_reason = RejectionReasonFactory(company=other_company, label="Elsewhere")
    inactive = RejectionReasonFactory(company=w.company, label="Retired", status="inactive")
    for reason_id in (foreign_reason.pk, inactive.pk, "00000000-0000-0000-0000-000000000000"):
        assert_problem(
            post(client, url, {"rejectionReasonId": str(reason_id)}), 400, "VALIDATION_ERROR"
        )
    assert_problem(post(client, url, {}), 400, "VALIDATION_ERROR")
    assert stage_of(w.a1) == "applied"


def test_reject_permissions(w, api, outsider):
    url = f"{BASE}/applications/{w.a1.pk}/reject"
    assert_permission_matrix(
        url, "post", allowed=[w.hr, w.rec], denied=[w.hm, w.panel_user, w.nobody],
        data_factory=lambda u: {"rejectionReasonId": str(w.reason.pk)},
    )  # fmt: skip
    assert_other_company_denied(api(outsider), "post", url, {"rejectionReasonId": str(w.reason.pk)})


def test_reject_with_email_queues_a_rejection_message(w, api, mail_outbox, on_commit):
    sender = SenderAddress.objects.create(
        company=w.company, from_name="HR", from_email="hr@vdtc.co.in"
    )
    body = {
        "rejectionReasonId": str(w.reason.pk),
        "sendEmail": True,
        "senderId": str(sender.pk),
        "cc": ["manager@vdtc.co.in"],
    }
    with on_commit():
        resp = post(api(w.rec), f"applications/{w.a1.pk}/reject", body)
    assert resp.status_code == 200, resp.content
    [message] = mail_outbox.for_type("rejection")
    assert message.application_id == w.a1.pk and message.sender_id == sender.pk
    assert message.to == [w.a1.candidate.email] and message.cc == ["manager@vdtc.co.in"]
    assert message.triggered_by_id == w.rec.pk
    assert (
        Event.objects.filter(event_type="applications.application.rejection_emailed").count() == 1
    )


def test_reject_without_email_sends_nothing(w, api, mail_outbox):
    post(api(w.rec), f"applications/{w.a1.pk}/reject", {"rejectionReasonId": str(w.reason.pk)})
    assert len(mail_outbox) == 0


def test_reject_email_cc_must_be_a_company_domain_and_nothing_changes(w, api, mail_outbox):
    body = {"rejectionReasonId": str(w.reason.pk), "sendEmail": True, "cc": ["boss@gmail.com"]}
    resp = post(api(w.rec), f"applications/{w.a1.pk}/reject", body)
    assert_problem(resp, 400, "CC_DOMAIN_NOT_ALLOWED")
    assert stage_of(w.a1) == "applied"  # the whole reject rolled back
    assert len(mail_outbox) == 0


def test_reject_email_sender_must_be_one_of_the_companys(w, api, other_company, mail_outbox):
    foreign_sender = SenderAddress.objects.create(
        company=other_company, from_name="X", from_email="x@vite.co.in"
    )
    body = {
        "rejectionReasonId": str(w.reason.pk),
        "sendEmail": True,
        "senderId": str(foreign_sender.pk),
    }
    resp = post(api(w.rec), f"applications/{w.a1.pk}/reject", body)
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert stage_of(w.a1) == "applied" and len(mail_outbox) == 0


# --- restore ---------------------------------------------------------------------------------


def rejected(w, **kw):
    return ApplicationFactory(
        job_post=w.j1, stage="rejected", stage_before_rejection="shortlisted", **kw
    )


def test_restore_by_hr_admin_returns_to_the_previous_stage(w, api):
    application = rejected(w)
    resp = post(
        api(w.hr), f"applications/{application.pk}/restore", {"reason": "Rejected by mistake"}
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["stage"] == "shortlisted" and resp.json()["isOpen"] is True
    application.refresh_from_db()
    assert application.rejection_reason is None and application.stage_before_rejection == ""


def test_restore_by_recruiter_is_denied(w, api):
    application = rejected(w)
    assert (
        api(w.rec)
        .post(f"{BASE}/applications/{application.pk}/restore", {"reason": "x"}, format="json")
        .status_code
        == 403
    )
    assert stage_of(application) == "rejected"


def test_restore_runs_twice_the_second_is_refused(w, api):
    application = rejected(w)
    client = api(w.hr)
    url = f"applications/{application.pk}/restore"
    assert post(client, url, {"reason": "Rejected by mistake"}).status_code == 200
    moves = StageMove.objects.filter(application=application).count()
    assert_problem(
        post(client, url, {"reason": "Rejected by mistake"}), 409, "STAGE_TRANSITION_NOT_ALLOWED"
    )
    assert StageMove.objects.filter(application=application).count() == moves


def test_restore_needs_a_reason_and_a_rejected_application(w, api):
    client = api(w.hr)
    application = rejected(w)
    assert_problem(
        post(client, f"applications/{application.pk}/restore", {"reason": "  "}),
        400,
        "VALIDATION_ERROR",
    )
    assert_problem(
        post(client, f"applications/{w.a1.pk}/restore", {"reason": "Because"}),
        409,
        "STAGE_TRANSITION_NOT_ALLOWED",
    )
    hired = ApplicationFactory(job_post=w.j1, stage="hired")
    assert_problem(
        post(client, f"applications/{hired.pk}/restore", {"reason": "Because"}),
        409,
        "STAGE_TRANSITION_NOT_ALLOWED",
    )


def test_restore_conflicting_with_a_newer_application_is_already_applied(w, api):
    application = rejected(w)
    ApplicationFactory(job_post=w.j1, candidate=application.candidate, stage="applied")
    resp = post(
        api(w.hr), f"applications/{application.pk}/restore", {"reason": "Rejected by mistake"}
    )
    assert_problem(resp, 409, "ALREADY_APPLIED")
    assert stage_of(application) == "rejected"


def test_restore_other_company_denied(w, api, outsider, foreign):
    assert_other_company_denied(
        api(outsider), "post", f"{BASE}/applications/{w.a1.pk}/restore", {"reason": "x"}
    )
    assert_problem(
        post(api(w.hr), f"applications/{foreign.pk}/restore", {"reason": "Because"}),
        404,
        "NOT_FOUND",
    )


# --- bulk ------------------------------------------------------------------------------------


def test_bulk_move_reports_every_row(w, api, foreign):
    ids = [w.a1.pk, w.a2.pk, w.ap_live.pk, foreign.pk, "not-an-id"]
    resp = post(
        api(w.rec), "applications/bulk/move", {"ids": [str(i) for i in ids], "toStage": "screening"}
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    by_id = {r["id"]: r for r in body["results"]}
    assert (body["succeeded"], body["failed"]) == (2, 3)
    assert by_id[str(w.a1.pk)]["ok"] and by_id[str(w.a2.pk)]["ok"]
    assert by_id[str(w.ap_live.pk)]["code"] == "STAGE_TRANSITION_NOT_ALLOWED"
    assert by_id[str(foreign.pk)]["code"] == "NOT_FOUND"
    assert by_id["not-an-id"]["code"] == "VALIDATION_ERROR"
    assert stage_of(w.a1) == "screening" and stage_of(w.ap_live) == "interview"
    assert Event.objects.filter(event_type="applications.application.bulk_moved").count() == 1


def test_bulk_move_runs_twice_second_run_fails_every_row_with_already_in_stage(w, api):
    client = api(w.rec)
    body = {"ids": [str(w.a1.pk), str(w.a2.pk)], "toStage": "screening"}
    assert post(client, "applications/bulk/move", body).json()["succeeded"] == 2
    again = post(client, "applications/bulk/move", body).json()
    assert again["succeeded"] == 0 and {r["code"] for r in again["results"]} == {"ALREADY_IN_STAGE"}


def test_bulk_move_replay_with_the_same_key_is_stored(w, api):
    client = api(w.rec)
    body = {"ids": [str(w.a1.pk)], "toStage": "screening"}
    first = post(client, "applications/bulk/move", body, HTTP_IDEMPOTENCY_KEY="bulk-move-0001")
    second = post(client, "applications/bulk/move", body, HTTP_IDEMPOTENCY_KEY="bulk-move-0001")
    assert second["Idempotent-Replay"] == "true" and second.json() == first.json()


def test_bulk_move_by_filter(w, api):
    resp = post(
        api(w.hr),
        "applications/bulk/move",
        {"filter": {"job": str(w.j1.pk)}, "toStage": "shortlisted"},
    )
    assert resp.status_code == 200 and resp.json()["succeeded"] == 1
    assert stage_of(w.a1) == "shortlisted"


def test_bulk_reject_one_reason_for_all_with_a_partial_failure(w, api, mail_outbox):
    hired = ApplicationFactory(job_post=w.j1, stage="hired")
    ids = [str(w.a1.pk), str(w.a2.pk), str(hired.pk)]
    body = {"ids": ids, "rejectionReasonId": str(w.reason.pk), "sendEmail": True}
    resp = post(api(w.hr), "applications/bulk/reject", body)
    assert resp.status_code == 200, resp.content
    result = resp.json()
    assert (result["succeeded"], result["failed"]) == (2, 1)
    failed = next(r for r in result["results"] if not r["ok"])
    assert failed["id"] == str(hired.pk) and failed["code"] == "STAGE_TRANSITION_NOT_ALLOWED"
    assert stage_of(w.a1) == "rejected" and stage_of(hired) == "hired"
    assert len(mail_outbox.for_type("rejection")) == 2  # none for the row that failed


def test_bulk_endpoints_permissions_and_scope(w, api, outsider, foreign):
    for path, body in (
        ("applications/bulk/move", {"ids": [str(w.a1.pk)], "toStage": "screening"}),
        (
            "applications/bulk/reject",
            {"ids": [str(w.a1.pk)], "rejectionReasonId": str(w.reason.pk)},
        ),
        ("applications/bulk/tag", {"ids": [str(w.a1.pk)], "name": "x"}),
    ):
        for user in (w.panel_user, w.nobody):
            assert api(user).post(f"{BASE}/{path}", body, format="json").status_code == 403, path
        assert_other_company_denied(api(outsider), "post", f"{BASE}/{path}", body)
    # an HM may not move, but may tag within their own departments only
    hm_tag = post(
        api(w.hm),
        "applications/bulk/tag",
        {"ids": [str(w.a1.pk), str(w.a2.pk), str(foreign.pk)], "name": "keen"},
    ).json()
    codes = {r["id"]: r.get("code") for r in hm_tag["results"]}
    assert codes[str(w.a1.pk)] is None
    assert codes[str(w.a2.pk)] == "NOT_FOUND" and codes[str(foreign.pk)] == "NOT_FOUND"


def test_bulk_requires_a_selection(w, api):
    assert post(api(w.hr), "applications/bulk/move", {"toStage": "screening"}).status_code == 400
