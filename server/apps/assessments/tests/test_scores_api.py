"""Test scores: one candidate and the day grid (U26 C1, H05, H09, H10, plan Tab 3 versioning)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Application
from apps.assessments.factories import AssessmentFactory, AssessmentFileFactory
from apps.assessments.models import Assessment, AssessmentResult
from apps.interviews.factories import InterviewBatchFactory, InterviewFactory
from apps.interviews.models import Interview
from apps.jobs.factories import build_scoping_world
from apps.jobs.models import JobPost
from core.errors import StateNotAllowed
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_no_internal_fields,
    assert_other_company_denied,
    assert_problem,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def w(company):
    return build_scoping_world(company)


@pytest.fixture
def day(w):
    """A test set (max 50, pass 20, Set A and Set B) and a round-1 day with three candidates on j1."""
    v1 = AssessmentFactory(job_post=w.j1, max_marks=Decimal("50.0"), pass_marks=Decimal("20.0"))
    AssessmentFileFactory(assessment=v1, label="Set A")
    AssessmentFileFactory(assessment=v1, label="Set B")
    batch = InterviewBatchFactory(job_post=w.j1)
    start = timezone.now() + dt.timedelta(days=5)
    apps = []
    for index in range(3):
        app = ApplicationFactory(job_post=w.j1, stage="interview")
        InterviewFactory(
            application=app, batch=batch, starts_at=start + dt.timedelta(minutes=30 * index)
        )
        apps.append(app)
    return type("Day", (), {"v1": v1, "batch": batch, "apps": apps})


def one_url(company, app):
    return f"/api/v1/c/{company.slug}/applications/{app.pk}/assessment-result"


def grid_url(company, batch):
    return f"/api/v1/c/{company.slug}/interview-batches/{batch.pk}/assessment-results"


def score(api, user, company, app, **body):
    body = {"attended": True, "marks": 32.5, "setLabel": "Set A", "remark": "", **body}
    return api(user).post(one_url(company, app), body, format="json")


# --- single entry ---------------------------------------------------------------------------------


def test_first_result_is_recorded_and_locks_the_version(api, w, day):
    app = day.apps[0]
    resp = score(api, w.hr, w.company, app, remark="  Neat work ")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["result"]["marks"] == 32.5 and body["result"]["maxMarks"] == 50.0
    assert body["result"]["passMarks"] == 20.0 and body["result"]["setLabel"] == "Set A"
    assert body["result"]["remark"] == "Neat work" and body["result"]["version"] == 1
    assert body["result"]["revision"] == 1 and body["corrected"] is False
    assert len(body["history"]) == 1 and body["canScore"] is True
    day.v1.refresh_from_db()
    assert day.v1.locked is True
    row = AssessmentResult.objects.get(application=app)
    assert row.assessment_id == day.v1.pk and row.entered_by_id == w.hr.pk
    assert_event("assessments.result.recorded", subject=app, count=1)


def test_hiring_manager_can_score_in_scope_and_recruiter_cannot(api, w, day):
    assert score(api, w.hm, w.company, day.apps[0]).status_code == 201
    resp = score(api, w.rec, w.company, day.apps[1])
    assert_problem(resp, 403, "FORBIDDEN")
    assert not AssessmentResult.objects.filter(application=day.apps[1]).exists()


def test_panel_member_and_nobody_cannot_score(api, w, day):
    assert_problem(score(api, w.panel_user, w.company, day.apps[0]), 403, "FORBIDDEN")
    assert_problem(score(api, w.nobody, w.company, day.apps[0]), 403, "FORBIDDEN")


def test_hiring_manager_outside_the_job_scope_gets_404(api, w, day):
    # w.hm is a hiring manager of d1 only; ap_live belongs to jp (dept 2), not theirs.
    AssessmentFactory(job_post=w.jp)
    resp = score(api, w.hm, w.company, w.ap_live)
    assert_problem(resp, 404, "NOT_FOUND")


def test_other_company_is_denied(api, w, day, outsider):
    assert_other_company_denied(
        api(outsider), "post", one_url(w.company, day.apps[0]), {"attended": True, "marks": 1}
    )
    assert_other_company_denied(api(outsider), "get", one_url(w.company, day.apps[0]))
    assert_other_company_denied(api(outsider), "get", grid_url(w.company, day.batch))
    assert_other_company_denied(
        api(outsider), "put", grid_url(w.company, day.batch), {"rows": [{"applicationId": "x"}]}
    )


@pytest.mark.parametrize(
    "marks, field",
    [
        (50.5, "marks"),
        (51, "marks"),
        (-1, "marks"),
        (7.25, "marks"),
        ("abc", "marks"),
        (None, "marks"),
    ],
)
def test_marks_bounds_and_decimals(api, w, day, marks, field):
    resp = score(api, w.hr, w.company, day.apps[0], marks=marks)
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert field in body["fieldErrors"]
    assert not AssessmentResult.objects.exists()


def test_marks_at_the_edges_and_one_decimal_are_accepted(api, w, day):
    assert score(api, w.hr, w.company, day.apps[0], marks=0).status_code == 201
    assert score(api, w.hr, w.company, day.apps[1], marks=50).status_code == 201
    assert score(api, w.hr, w.company, day.apps[2], marks="7.5").json()["result"]["marks"] == 7.5


def test_wrong_set_label_is_refused_and_the_canonical_spelling_is_stored(api, w, day):
    resp = score(api, w.hr, w.company, day.apps[0], setLabel="Set Z")
    assert "setLabel" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    missing = score(api, w.hr, w.company, day.apps[0], setLabel="")
    assert "setLabel" in assert_problem(missing, 400, "VALIDATION_ERROR")["fieldErrors"]
    ok = score(api, w.hr, w.company, day.apps[0], setLabel="  set   b ")
    assert ok.status_code == 201 and ok.json()["result"]["setLabel"] == "Set B"


def test_absent_candidate_has_no_marks(api, w, day):
    bad = score(api, w.hr, w.company, day.apps[0], attended=False, marks=10, setLabel="")
    assert "marks" in assert_problem(bad, 400, "VALIDATION_ERROR")["fieldErrors"]
    ok = score(api, w.hr, w.company, day.apps[0], attended=False, marks=None, setLabel="")
    body = ok.json()
    assert ok.status_code == 201 and body["result"]["attended"] is False
    assert body["result"]["marks"] is None


def test_no_test_set_is_a_conflict(api, w):
    batch = InterviewBatchFactory(job_post=w.j2)
    app = ApplicationFactory(job_post=w.j2, stage="interview")
    InterviewFactory(application=app, batch=batch)
    assert_problem(score(api, w.hr, w.company, app), 409, "STATE_NOT_ALLOWED")


def test_closed_application_cannot_get_a_first_score(api, w, day):
    closed = ApplicationFactory(job_post=w.j1, stage="rejected")
    assert_problem(score(api, w.hr, w.company, closed), 409, "STATE_NOT_ALLOWED")


# --- runs twice and corrections ----------------------------------------------------------------------


def test_the_same_payload_twice_is_a_conflict_with_one_row(api, w, day):
    app = day.apps[0]
    assert score(api, w.hr, w.company, app).status_code == 201
    again = score(api, w.hr, w.company, app)  # a new Idempotency-Key: a real second run
    assert_problem(again, 409, "CONFLICT")
    assert AssessmentResult.objects.filter(application=app).count() == 1
    assert_event("assessments.result.recorded", count=1)


def test_a_replay_with_the_same_idempotency_key_returns_the_first_answer(api, w, day):
    app = day.apps[0]
    body = {"attended": True, "marks": 40, "setLabel": "Set A"}
    first = api(w.hr).post(
        one_url(w.company, app), body, format="json", HTTP_IDEMPOTENCY_KEY="u26-replay-key"
    )
    second = api(w.hr).post(
        one_url(w.company, app), body, format="json", HTTP_IDEMPOTENCY_KEY="u26-replay-key"
    )
    assert first.status_code == second.status_code == 201
    assert AssessmentResult.objects.filter(application=app).count() == 1


def test_a_correction_without_a_reason_is_400(api, w, day):
    app = day.apps[0]
    score(api, w.hr, w.company, app)
    resp = score(api, w.hr, w.company, app, marks=35)
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "correctionReason" in body["fieldErrors"]
    assert AssessmentResult.objects.filter(application=app).count() == 1


def test_a_correction_is_a_new_row_that_supersedes_and_keeps_history(api, w, day):
    app = day.apps[0]
    score(api, w.hr, w.company, app, marks=32.5)
    resp = score(api, w.hm, w.company, app, marks=36, correctionReason="Added the last page")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["corrected"] is True and body["result"]["marks"] == 36.0
    assert body["result"]["revision"] == 2 and body["result"]["enteredBy"] == w.hm.full_name
    assert [h["marks"] for h in body["history"]] == [36.0, 32.5]
    assert [h["isCurrent"] for h in body["history"]] == [True, False]
    assert body["history"][0]["correctionReason"] == "Added the last page"
    rows = list(AssessmentResult.objects.filter(application=app).order_by("created_at"))
    assert len(rows) == 2 and rows[1].supersedes_id == rows[0].pk
    assert rows[0].marks == Decimal("32.5")  # untouched
    event = Event.objects.get(event_type="assessments.result.corrected")
    assert event.payload["reason"] == "Added the last page"
    assert event.payload["before"]["marks"] == "32.5" and event.payload["after"]["marks"] == "36.0"


def test_a_correction_twice_is_a_conflict(api, w, day):
    app = day.apps[0]
    score(api, w.hr, w.company, app, marks=10)
    assert score(api, w.hr, w.company, app, marks=12, correctionReason="typo").status_code == 200
    again = score(api, w.hr, w.company, app, marks=12, correctionReason="typo")
    assert_problem(again, 409, "CONFLICT")
    assert AssessmentResult.objects.filter(application=app).count() == 2


def test_a_stale_revision_is_refused(api, w, day):
    app = day.apps[0]
    score(api, w.hr, w.company, app, marks=10)
    score(api, w.hr, w.company, app, marks=12, correctionReason="first fix")
    stale = score(
        api, w.hm, w.company, app, marks=14, correctionReason="second fix", expectedRevision=1
    )
    assert_problem(stale, 409, "STALE_WRITE")
    fresh = score(
        api, w.hm, w.company, app, marks=14, correctionReason="second fix", expectedRevision=2
    )
    assert fresh.status_code == 200


def test_correction_keeps_the_version_used_after_the_test_set_changes(api, w, day):
    app = day.apps[0]
    score(api, w.hr, w.company, app, marks=40)
    # The test set changes after scoring began: version 2 with a lower maximum.
    resp = api(w.hr).put(
        f"/api/v1/c/{w.company.slug}/jobs/{w.j1.pk}/assessment",
        {"maxMarks": 30, "passMarks": 10, "instructions": "New"},
        format="json",
    )
    assert resp.json()["versionNo"] == 2
    fixed = score(api, w.hr, w.company, app, marks=45, correctionReason="re-added")
    assert fixed.status_code == 200 and fixed.json()["result"]["version"] == 1  # still version 1
    assert fixed.json()["result"]["maxMarks"] == 50.0
    # a candidate scored from now on uses version 2 and its maximum
    other = day.apps[1]
    too_high = score(api, w.hr, w.company, other, marks=40)
    assert_problem(too_high, 400, "VALIDATION_ERROR")
    ok = score(api, w.hr, w.company, other, marks=25, setLabel="Set A")
    assert ok.status_code == 201 and ok.json()["result"]["version"] == 2
    assert Assessment.objects.get(job_post=w.j1, version_no=2).locked is True


# --- reading the score -------------------------------------------------------------------------------


def test_panel_member_reads_the_score_of_a_candidate_with_a_live_interview(api, w):
    batch = InterviewBatchFactory(job_post=w.jp)
    Interview.objects.filter(application=w.ap_live).update(batch=batch)
    AssessmentFileFactory(assessment=AssessmentFactory(job_post=w.jp), label="Set A")
    assert score(api, w.hr, w.company, w.ap_live).status_code == 201
    got = api(w.panel_user).get(one_url(w.company, w.ap_live)).json()
    assert got["result"]["marks"] == 32.5 and got["canScore"] is False
    # no live interview -> not visible to the panel at all
    assert_problem(api(w.panel_user).get(one_url(w.company, w.ap_none)), 404, "NOT_FOUND")
    assert_problem(api(w.panel_user).get(one_url(w.company, w.ap_cancelled)), 404, "NOT_FOUND")


def test_panel_member_of_another_job_gets_404(api, w, day):
    # w.panel_user sits on jp only; the candidate belongs to j1.
    assert score(api, w.hr, w.company, day.apps[0]).status_code == 201
    assert_problem(api(w.panel_user).get(one_url(w.company, day.apps[0])), 404, "NOT_FOUND")
    assert_problem(api(w.panel_user).get(grid_url(w.company, day.batch)), 404, "NOT_FOUND")


def test_recruiter_can_read_but_not_write(api, w, day):
    score(api, w.hr, w.company, day.apps[0])
    got = api(w.rec).get(one_url(w.company, day.apps[0])).json()
    assert got["result"]["marks"] == 32.5 and got["canScore"] is False


def test_tab_for_an_application_without_a_result_or_test_set(api, w):
    got = api(w.hr).get(one_url(w.company, w.a1)).json()
    assert got["hasTestSet"] is False and got["result"] is None and got["history"] == []


def test_summary_provider_gives_the_latest_score_only_with_the_key(api, w, day, ctx_for):
    from apps.assessments.selectors import summary_provider

    app = day.apps[0]
    score(api, w.hr, w.company, app, marks=21)
    hr_ctx = ctx_for(w.hr, w.company)
    assert summary_provider(app, hr_ctx)["result"]["marks"] == 21.0
    nobody_ctx = ctx_for(w.nobody, w.company)
    assert summary_provider(app, nobody_ctx) == {}


def test_latest_result_selector_shape(api, w, day):
    from apps.assessments.selectors import latest_result

    app = day.apps[0]
    assert latest_result(app.pk) is None
    score(api, w.hr, w.company, app, marks=21, remark="ok")
    got = latest_result(app.pk)
    assert {
        "marks",
        "maxMarks",
        "passMarks",
        "setLabel",
        "remark",
        "enteredBy",
        "enteredAt",
        "version",
    } <= set(got)
    assert got["marks"] == 21.0 and got["version"] == 1


# --- the day grid ------------------------------------------------------------------------------------


def test_grid_get_lists_candidates_in_slot_order_with_max_marks(api, w, day):
    score(api, w.hr, w.company, day.apps[1], marks=18)
    body = api(w.hr).get(grid_url(w.company, day.batch)).json()
    assert [r["applicationId"] for r in body["rows"]] == [str(a.pk) for a in day.apps]
    assert body["maxMarks"] == 50.0 and body["setLabels"] == ["Set A", "Set B"]
    assert body["canScore"] is True and body["batch"]["roundNo"] == 1
    assert body["rows"][0]["result"] is None and body["rows"][1]["result"]["marks"] == 18.0
    assert "email" not in str(body).lower() and "phone" not in str(body).lower()


def test_grid_get_skips_cancelled_interviews(api, w, day):
    extra = ApplicationFactory(job_post=w.j1, stage="shortlisted")
    InterviewFactory(application=extra, batch=day.batch, state="cancelled")
    body = api(w.hr).get(grid_url(w.company, day.batch)).json()
    assert len(body["rows"]) == 3


def put_rows(api, user, company, batch, rows):
    return api(user).put(grid_url(company, batch), {"rows": rows}, format="json")


def row(app, **extra):
    return {
        "applicationId": str(app.pk),
        "attended": True,
        "marks": 30,
        "setLabel": "Set A",
        "remark": "",
        **extra,
    }


def test_grid_put_saves_rows_and_reports_per_row(api, w, day):
    a, b, c = day.apps
    resp = put_rows(
        api,
        w.hr,
        w.company,
        day.batch,
        [row(a, marks=41.5), row(b, marks=99), row(c, attended=False, marks=None, setLabel="")],
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert (body["succeeded"], body["failed"]) == (2, 1)
    by_id = {r["id"]: r for r in body["results"]}
    assert by_id[str(a.pk)]["ok"] is True and by_id[str(c.pk)]["ok"] is True
    failed = by_id[str(b.pk)]
    assert failed["ok"] is False and failed["code"] == "VALIDATION_ERROR"
    assert "marks" in failed["fieldErrors"]
    assert AssessmentResult.objects.filter(application=a).count() == 1
    assert not AssessmentResult.objects.filter(application=b).exists()  # the failed row rolled back
    assert_event("assessments.result.recorded", count=2)
    day.v1.refresh_from_db()
    assert day.v1.locked is True


def test_grid_put_twice_fails_the_rows_with_conflict(api, w, day):
    rows = [row(day.apps[0], marks=22), row(day.apps[1], marks=23)]
    assert put_rows(api, w.hr, w.company, day.batch, rows).json()["succeeded"] == 2
    again = put_rows(api, w.hr, w.company, day.batch, rows).json()
    assert again["succeeded"] == 0 and {r["code"] for r in again["results"]} == {"CONFLICT"}
    assert AssessmentResult.objects.count() == 2


def test_grid_put_corrects_with_reason_and_refuses_without(api, w, day):
    a = day.apps[0]
    put_rows(api, w.hr, w.company, day.batch, [row(a, marks=22)])
    bad = put_rows(api, w.hr, w.company, day.batch, [row(a, marks=25)]).json()
    assert bad["results"][0]["code"] == "VALIDATION_ERROR"
    assert "correctionReason" in bad["results"][0]["fieldErrors"]
    ok = put_rows(
        api,
        w.hr,
        w.company,
        day.batch,
        [row(a, marks=25, correctionReason="re-checked", expectedRevision=1)],
    ).json()
    assert ok["succeeded"] == 1
    assert AssessmentResult.objects.filter(application=a).count() == 2


def test_grid_put_refuses_candidates_that_are_not_on_the_day(api, w, day):
    stranger = ApplicationFactory(job_post=w.j1, stage="interview")
    body = put_rows(api, w.hr, w.company, day.batch, [row(stranger)]).json()
    assert body["results"][0]["code"] == "NOT_FOUND"
    assert not AssessmentResult.objects.exists()


def test_grid_put_row_listed_twice_only_saves_the_first(api, w, day):
    a = day.apps[0]
    body = put_rows(api, w.hr, w.company, day.batch, [row(a, marks=10), row(a, marks=20)]).json()
    assert (body["succeeded"], body["failed"]) == (1, 1)
    assert AssessmentResult.objects.get(application=a).marks == Decimal("10.0")


def test_grid_permissions(api, w, day):
    rows = [row(day.apps[0])]
    assert put_rows(api, w.hm, w.company, day.batch, rows).status_code == 200
    assert_problem(put_rows(api, w.rec, w.company, day.batch, rows), 403, "FORBIDDEN")
    assert_problem(put_rows(api, w.panel_user, w.company, day.batch, rows), 403, "FORBIDDEN")
    # recruiter and the day's panel may read, with the same body
    assert api(w.rec).get(grid_url(w.company, day.batch)).status_code == 200
    # a hiring manager outside the job's scope gets 404 on both verbs
    other = InterviewBatchFactory(job_post=w.j2)
    assert_problem(api(w.hm).get(grid_url(w.company, other)), 404, "NOT_FOUND")
    assert_problem(put_rows(api, w.hm, w.company, other, rows), 404, "NOT_FOUND")


def test_grid_rejects_an_empty_or_oversized_body(api, w, day):
    assert_problem(put_rows(api, w.hr, w.company, day.batch, []), 400, "VALIDATION_ERROR")
    from apps.assessments import scoring

    with pytest.raises(Exception) as caught:  # noqa: PT011
        scoring.record_grid(
            type("C", (), {})(),
            day.batch,
            [("x", scoring.Entry(True, 1))] * (scoring.MAX_GRID_ROWS + 1),
        )
    assert getattr(caught.value, "code", "") == "TOO_MANY_ROWS"


def test_the_score_is_in_no_public_payload(api, w, day, anon_api):
    from core import registries

    app = day.apps[0]
    score(api, w.hr, w.company, app, marks=47.5, remark="SECRET-REMARK")
    for _section, fn in registries.status_sections.ordered():
        payload = fn(app)
        if payload is None:
            continue
        assert_no_internal_fields(payload)
        blob = str(payload)
        assert "47.5" not in blob and "SECRET-REMARK" not in blob
    assert anon_api.get(one_url(w.company, app)).status_code == 401
    assert anon_api.get(grid_url(w.company, day.batch)).status_code == 401


# --- review fixes (C4): L3 lock re-read, L4 grid cap, L5 event payloads, L6 closed corrections ----


def _close(app, stage):
    Application.objects.filter(pk=app.pk).update(stage=stage, is_open=False)


def test_a_stale_application_object_is_re_read_under_the_lock(api, w, day, ctx_for):
    from django.db import transaction

    from apps.assessments import scoring

    stale = day.apps[0]  # loaded while open
    _close(stale, "hired")  # a reject committed after it was loaded
    ctx = ctx_for(w.hr, w.company)
    entry = scoring.Entry(True, Decimal("30"), set_label="Set A")
    with pytest.raises(StateNotAllowed), transaction.atomic():
        job = JobPost.objects.select_for_update().get(pk=w.j1.pk)
        scoring.apply_entry(ctx, job, stale, entry)
    assert AssessmentResult.objects.filter(application=stale).count() == 0


def test_the_grid_body_is_capped_at_the_row_limit(api, w, day):
    from apps.assessments import scoring

    rows = [row(day.apps[0])] * (scoring.MAX_GRID_ROWS + 1)
    resp = put_rows(api, w.hr, w.company, day.batch, rows)
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_events_carry_the_correction_reason_but_never_the_remark(api, w, day):
    app = day.apps[0]
    secret = "Candidate cried during the test, mentioned a health issue"
    score(api, w.hr, w.company, app, marks=30, remark=secret)
    score(
        api, w.hr, w.company, app, marks=31, remark="Changed note SECRET-2", correctionReason="Typo"
    )
    events = Event.objects.filter(
        event_type__in=["assessments.result.recorded", "assessments.result.corrected"]
    )
    assert events.count() == 2
    blob = str([e.payload for e in events])
    assert secret not in blob and "SECRET-2" not in blob
    corrected = events.get(event_type="assessments.result.corrected")
    assert corrected.payload["reason"] == "Typo" and corrected.payload["remark_changed"] is True


def test_a_closed_application_is_corrected_by_an_hr_admin_only(api, w, day):
    app = day.apps[0]
    assert score(api, w.hr, w.company, app, marks=30).status_code == 201
    _close(app, "hired")
    denied = score(api, w.hm, w.company, app, marks=33, correctionReason="Late fix")
    assert_problem(denied, 403, "FORBIDDEN")
    ok = score(api, w.hr, w.company, app, marks=33, correctionReason="Late fix")
    assert ok.status_code == 200, ok.content
    assert AssessmentResult.objects.filter(application=app).count() == 2
