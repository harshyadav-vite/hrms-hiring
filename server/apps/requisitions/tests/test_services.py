"""The requisition workflow services (U11 C1): every legal and illegal transition, runs-twice,
numbering, separation of duties, F01 and F02, events with before/after."""

from __future__ import annotations

import datetime as dt

import pytest
from django.db import connection

from apps.masters.models import Department
from apps.requisitions import services
from apps.requisitions.factories import RequisitionFactory
from apps.requisitions.models import Requisition
from core.errors import (
    Forbidden,
    NotFound,
    StaleWrite,
    StateNotAllowed,
    ValidationFailed,
)
from core.models import Event
from core.sequences import ist_today
from core.testing.asserts import assert_event, assert_runs_twice

pytestmark = pytest.mark.django_db


@pytest.fixture
def hm(make_user, company, department):
    return make_user(company=company, roles=["hiring_manager"], departments=[department])


@pytest.fixture
def hm_ctx(ctx_for, hm, company):
    return ctx_for(hm, company)


@pytest.fixture
def hr_ctx(ctx_for, hr_admin, company):
    return ctx_for(hr_admin, company)


@pytest.fixture
def ta_ctx(ctx_for, tech_admin, company):
    return ctx_for(tech_admin, company)


def data(dept, /, **over):
    base = {
        "department": str(dept.pk),
        "role_title": "Audit Associate",
        "grade": "L2",
        "openings": 2,
        "reason": "new_role",
        "justification": "New engagement.",
        "budget_min": 400000,
        "budget_max": 600000,
        "target_joining": "2027-02-01",
    }
    base.update(over)
    return base


@pytest.fixture
def draft(hm_ctx, department):
    return services.create_requisition(hm_ctx, data(department))


@pytest.fixture
def submitted(hm_ctx, draft):
    return services.submit_requisition(hm_ctx, draft.pk)


# --- create ---


def test_create_makes_a_draft_without_a_number_and_logs_it(hm_ctx, hm, department):
    req = services.create_requisition(hm_ctx, data(department))
    assert req.state == "draft" and req.number is None
    assert req.raised_by == hm and req.company == hm_ctx.company
    event = Event.objects.get(event_type="requisitions.requisition.created", subject_id=req.pk)
    assert event.payload["before"] == {}
    assert event.payload["after"]["role_title"] == "Audit Associate"
    assert event.payload["after"]["state"] == "draft"
    assert event.subject_type == "requisitions.requisition"


def test_create_needs_the_create_key(ctx_for, recruiter, company, department):
    with pytest.raises(Forbidden):
        services.create_requisition(ctx_for(recruiter, company), data(department))
    assert Requisition.objects.count() == 0


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"role_title": "  "}, "role_title"),
        ({"openings": 0}, "openings"),
        ({"openings": None}, "openings"),
        ({"openings": "abc"}, "openings"),
        ({"openings": 1.5}, "openings"),
        ({"budget_min": -1}, "budget_min"),
        ({"budget_min": 700000, "budget_max": 600000}, "budget_max"),
        ({"reason": "weird"}, "reason"),
        ({"target_joining": "not-a-date"}, "target_joining"),
        ({"department": None}, "department"),
        ({"department": "not-a-uuid"}, "department"),
        ({"role_title": "x" * 201}, "role_title"),
    ],
)
def test_create_validates_fields(hm_ctx, department, change, field):
    with pytest.raises(ValidationFailed) as caught:
        services.create_requisition(hm_ctx, data(department, **change))
    assert field in caught.value.field_errors
    assert Requisition.objects.count() == 0


def test_department_must_be_an_active_department_of_the_company(hm_ctx, other_company, company):
    foreign = Department.objects.create(company=other_company, name="Tax", code="TAX")
    inactive = Department.objects.create(company=company, name="Old", code="OLD", status="inactive")
    for dept in (foreign, inactive):
        with pytest.raises(ValidationFailed) as caught:
            services.create_requisition(hm_ctx, data(dept))
        assert "department" in caught.value.field_errors


def test_replacement_needs_justification_grade_and_replacing_whom(hm_ctx, department):
    with pytest.raises(ValidationFailed) as caught:
        services.create_requisition(
            hm_ctx,
            data(department, reason="replacement", replacing_whom="", grade="", justification=""),
        )
    assert set(caught.value.field_errors) == {"replacing_whom", "grade", "justification"}
    req = services.create_requisition(
        hm_ctx, data(department, reason="replacement", replacing_whom="A. Sharma")
    )
    assert req.replacing_whom == "A. Sharma"


def test_a_new_role_drops_replacing_whom(hm_ctx, department):
    req = services.create_requisition(hm_ctx, data(department, replacing_whom="Someone"))
    assert req.replacing_whom == ""


REHIRE = {"former_employee_name": "Asha Verma", "former_employee_id": "VT-0412"}


def test_rehire_needs_name_id_and_justification(hm_ctx, department):
    with pytest.raises(ValidationFailed) as caught:
        services.create_requisition(hm_ctx, data(department, reason="rehire", justification=""))
    assert set(caught.value.field_errors) == {
        "former_employee_name",
        "former_employee_id",
        "justification",
    }
    req = services.create_requisition(hm_ctx, data(department, reason="rehire", **REHIRE))
    assert (req.former_employee_name, req.former_employee_id) == ("Asha Verma", "VT-0412")
    assert req.replacing_whom == ""
    event = Event.objects.get(event_type="requisitions.requisition.created", subject_id=req.pk)
    assert event.payload["after"]["former_employee_id"] == "VT-0412"  # internal audit trail


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("former_employee_id", "VT 0412; DROP"),
        ("former_employee_id", "<b>1</b>"),
        ("former_employee_id", "-12"),
        ("former_employee_id", "A" * 41),
        ("former_employee_name", "<script>alert(1)</script>"),
        ("former_employee_name", "N" * 201),
        ("former_employee_name", "Line\nBreak"),
    ],
)
def test_rehire_fields_reject_bad_values(hm_ctx, department, field, value):
    with pytest.raises(ValidationFailed) as caught:
        services.create_requisition(
            hm_ctx, data(department, reason="rehire", **{**REHIRE, field: value})
        )
    assert field in caught.value.field_errors


def test_a_long_name_with_a_bad_character_keeps_the_length_message(hm_ctx, department):
    bad = "<" + "N" * 250
    with pytest.raises(ValidationFailed) as caught:
        services.create_requisition(
            hm_ctx,
            data(department, reason="rehire", **{**REHIRE, "former_employee_name": bad}),
        )
    assert caught.value.field_errors["former_employee_name"] == ["Use 200 characters or fewer."]


def test_former_employee_fields_are_dropped_for_other_reasons(hm_ctx, department):
    req = services.create_requisition(hm_ctx, data(department, **REHIRE))
    assert (req.former_employee_name, req.former_employee_id) == ("", "")
    other = services.create_requisition(
        hm_ctx, data(department, reason="replacement", replacing_whom="B", **REHIRE)
    )
    assert other.former_employee_name == "" and other.replacing_whom == "B"


def test_switching_to_rehire_and_back_clears_the_fields_and_runs_twice_quietly(hm_ctx, draft):
    first = services.update_requisition(hm_ctx, draft.pk, {"reason": "rehire", **REHIRE})
    assert first.former_employee_id == "VT-0412"
    services.update_requisition(hm_ctx, draft.pk, {"reason": "rehire", **REHIRE})  # runs twice
    assert_event("requisitions.requisition.updated", count=1)
    back = services.update_requisition(hm_ctx, draft.pk, {"reason": "new_role"})
    assert back.former_employee_name == "" and back.former_employee_id == ""
    with pytest.raises(ValidationFailed) as caught:
        services.update_requisition(hm_ctx, draft.pk, {"reason": "rehire"})
    assert {"former_employee_name", "former_employee_id"} <= set(caught.value.field_errors)


def test_unknown_reason_message_lists_the_choices(hm_ctx, department):
    with pytest.raises(ValidationFailed) as caught:
        services.create_requisition(hm_ctx, data(department, reason="boomerang"))
    assert "Rehire" in caught.value.field_errors["reason"][0]


def test_drafts_may_leave_budget_and_joining_empty(hm_ctx, department):
    req = services.create_requisition(
        hm_ctx, data(department, budget_min=None, budget_max=None, target_joining=None)
    )
    assert req.budget_min is None and req.target_joining is None


# --- update ---


def test_update_edits_a_draft_and_logs_before_after(hm_ctx, draft):
    req = services.update_requisition(
        hm_ctx, draft.pk, {"openings": 5, "role_title": "Senior Associate"}
    )
    assert req.openings == 5 and req.role_title == "Senior Associate"
    event = Event.objects.get(event_type="requisitions.requisition.updated", subject_id=req.pk)
    assert event.payload["before"] == {"openings": 2, "role_title": "Audit Associate"}
    assert event.payload["after"] == {"openings": 5, "role_title": "Senior Associate"}


def test_update_with_no_change_writes_no_event(hm_ctx, draft):
    services.update_requisition(hm_ctx, draft.pk, {"openings": 2})
    assert_event("requisitions.requisition.updated", count=0)


def test_update_checks_the_whole_requisition_not_only_the_sent_fields(hm_ctx, draft):
    with pytest.raises(ValidationFailed) as caught:
        services.update_requisition(hm_ctx, draft.pk, {"budget_min": 900000})  # above the max
    assert "budget_max" in caught.value.field_errors
    with pytest.raises(ValidationFailed):
        services.update_requisition(hm_ctx, draft.pk, {"reason": "replacement"})


def test_stale_write_is_refused(hm_ctx, draft):
    old = draft.updated_at - dt.timedelta(seconds=5)
    with pytest.raises(StaleWrite):
        services.update_requisition(hm_ctx, draft.pk, {"openings": 4}, expected_updated_at=old)
    fresh = services.update_requisition(
        hm_ctx, draft.pk, {"openings": 4}, expected_updated_at=draft.updated_at
    )
    assert fresh.openings == 4


def test_approved_requisition_is_locked_f02(hr_ctx, ctx_for, hm, company, hm_ctx, submitted):
    services.approve_requisition(hr_ctx, submitted.pk)
    with pytest.raises(services.RequisitionLocked) as caught:
        services.update_requisition(hm_ctx, submitted.pk, {"openings": 10})
    assert caught.value.code == "REQUISITION_LOCKED" and caught.value.http_status == 409
    submitted.refresh_from_db()
    assert submitted.openings == 2


def test_closed_requisition_is_locked_too(hr_ctx, hm_ctx, submitted):
    services.approve_requisition(hr_ctx, submitted.pk)
    services.close_requisition(hr_ctx, submitted.pk)
    with pytest.raises(services.RequisitionLocked):
        services.update_requisition(hm_ctx, submitted.pk, {"openings": 10})


def test_a_submitted_requisition_cannot_be_edited_while_it_awaits_a_decision(hm_ctx, submitted):
    with pytest.raises(StateNotAllowed):
        services.update_requisition(hm_ctx, submitted.pk, {"openings": 10})


def test_a_returned_requisition_can_be_edited_and_stays_returned(hr_ctx, hm_ctx, submitted):
    services.return_requisition(hr_ctx, submitted.pk, comment="Budget too high")
    req = services.update_requisition(hm_ctx, submitted.pk, {"budget_max": 500000})
    assert req.state == "returned" and req.budget_max == 500000


def test_only_the_raiser_edits_or_submits(ctx_for, make_user, company, department, draft, hr_ctx):
    other = make_user(company=company, roles=["hiring_manager"], departments=[department])
    other_ctx = ctx_for(other, company)
    for call in (
        lambda: services.update_requisition(other_ctx, draft.pk, {"openings": 3}),
        lambda: services.submit_requisition(other_ctx, draft.pk),
        lambda: services.update_requisition(hr_ctx, draft.pk, {"openings": 3}),
    ):
        with pytest.raises(Forbidden):
            call()


def test_a_requisition_outside_the_users_scope_is_not_found(ctx_for, make_user, company, draft):
    other_dept = Department.objects.create(company=company, name="Tax", code="TAX")
    stranger = make_user(company=company, roles=["hiring_manager"], departments=[other_dept])
    with pytest.raises(NotFound):
        services.update_requisition(ctx_for(stranger, company), draft.pk, {"openings": 3})


def test_another_company_cannot_touch_it(ctx_for, outsider, other_company, draft):
    ctx = ctx_for(outsider, other_company)
    for call in (
        lambda: services.update_requisition(ctx, draft.pk, {"openings": 3}),
        lambda: services.submit_requisition(ctx, draft.pk),
        lambda: services.approve_requisition(ctx, draft.pk),
        lambda: services.return_requisition(ctx, draft.pk, comment="x"),
        lambda: services.close_requisition(ctx, draft.pk),
    ):
        with pytest.raises(NotFound):
            call()


# --- submit and numbering ---


def test_submit_assigns_the_number_and_logs(hm_ctx, draft):
    req = services.submit_requisition(hm_ctx, draft.pk)
    year = ist_today().year
    assert req.state == "submitted"
    assert req.number == f"REQ-VDTC-{year}-0001"
    event = Event.objects.get(event_type="requisitions.requisition.submitted", subject_id=req.pk)
    assert event.payload["before"]["state"] == "draft"
    assert event.payload["after"]["state"] == "submitted"
    assert event.payload["after"]["number"] == req.number


def test_submit_runs_twice(hm_ctx, draft):
    assert_runs_twice(
        lambda: services.submit_requisition(hm_ctx, draft.pk),
        code="STATE_NOT_ALLOWED",
        model=Requisition,
    )
    assert_event("requisitions.requisition.submitted", count=1)
    draft.refresh_from_db()
    assert draft.number.endswith("-0001")


def test_numbers_count_per_company_and_year(
    ctx_for, make_user, company, other_company, department, hm_ctx, freeze_ist
):
    freeze_ist("30-06-2025 10:00")
    first = services.submit_requisition(
        hm_ctx, services.create_requisition(hm_ctx, data(department)).pk
    )
    second = services.submit_requisition(
        hm_ctx, services.create_requisition(hm_ctx, data(department)).pk
    )
    assert (first.number, second.number) == ("REQ-VDTC-2025-0001", "REQ-VDTC-2025-0002")

    vite_dept = Department.objects.create(company=other_company, name="Tax", code="TAX")
    vite_hm = make_user(company=other_company, roles=["hiring_manager"], departments=[vite_dept])
    vite_ctx = ctx_for(vite_hm, other_company)
    other = services.submit_requisition(
        vite_ctx, services.create_requisition(vite_ctx, data(vite_dept)).pk
    )
    assert other.number == "REQ-VITE-2025-0001"

    freeze_ist("31-12-2025 23:30")  # still 2025 in IST
    last = services.submit_requisition(
        hm_ctx, services.create_requisition(hm_ctx, data(department)).pk
    )
    assert last.number == "REQ-VDTC-2025-0003"
    freeze_ist(
        "01-01-2026 00:30"
    )  # 31 December in UTC but 2026 in IST: the sequence restarts (AS-29)
    third = services.submit_requisition(
        hm_ctx, services.create_requisition(hm_ctx, data(department)).pk
    )
    assert third.number == "REQ-VDTC-2026-0001"


def test_resubmitting_a_returned_requisition_keeps_its_number(hr_ctx, hm_ctx, submitted):
    number = submitted.number
    services.return_requisition(hr_ctx, submitted.pk, comment="Please justify")
    again = services.submit_requisition(hm_ctx, submitted.pk)
    assert again.number == number and again.state == "submitted"
    assert again.decided_by is None and again.decision_note == ""


def test_submit_needs_budget_and_joining_date(hm_ctx, department):
    req = services.create_requisition(
        hm_ctx, data(department, budget_min=None, budget_max=None, target_joining=None)
    )
    with pytest.raises(ValidationFailed) as caught:
        services.submit_requisition(hm_ctx, req.pk)
    assert set(caught.value.field_errors) == {"budget_min", "budget_max", "target_joining"}
    req.refresh_from_db()
    assert req.state == "draft" and req.number is None


def test_submit_uses_a_row_lock(hm_ctx, draft):
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as queries:
        services.submit_requisition(hm_ctx, draft.pk)
    assert any("FOR UPDATE" in q["sql"] for q in queries.captured_queries)


# --- approve ---


def test_approve_locks_and_logs(hr_ctx, hr_admin, submitted):
    req = services.approve_requisition(hr_ctx, submitted.pk, note="Go ahead")
    assert req.state == "approved" and req.decided_by == hr_admin
    assert req.decided_at is not None and req.decision_note == "Go ahead"
    event = Event.objects.get(event_type="requisitions.requisition.approved", subject_id=req.pk)
    assert event.payload["before"]["state"] == "submitted"
    assert event.payload["after"]["state"] == "approved"
    assert event.actor_id == hr_admin.pk
    assert event.payload["after"] == {"state": "approved", "decision_note": "Go ahead"}


def test_approve_runs_twice(hr_ctx, submitted):
    assert_runs_twice(
        lambda: services.approve_requisition(hr_ctx, submitted.pk),
        code="STATE_NOT_ALLOWED",
        model=Requisition,
    )
    assert_event("requisitions.requisition.approved", count=1)


def test_approve_uses_a_row_lock(hr_ctx, submitted):
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as queries:
        services.approve_requisition(hr_ctx, submitted.pk)
    assert any("FOR UPDATE" in q["sql"] for q in queries.captured_queries)


def test_approve_needs_the_approve_key(ctx_for, recruiter, company, submitted, hm_ctx):
    for ctx in (ctx_for(recruiter, company), hm_ctx):
        with pytest.raises(Forbidden) as caught:
            services.approve_requisition(ctx, submitted.pk)
        assert caught.value.code == "FORBIDDEN"
    submitted.refresh_from_db()
    assert submitted.state == "submitted"


def test_the_raiser_cannot_approve_or_return_their_own_requisition(
    ctx_for, make_user, company, department, submitted
):
    """C14: an HR admin who raised it can neither approve nor return it."""
    admin = make_user(company=company, roles=["hr_admin"], departments=[department])
    ctx = ctx_for(admin, company)
    own = services.create_requisition(ctx, data(department))
    services.submit_requisition(ctx, own.pk)
    for call in (
        lambda: services.approve_requisition(ctx, own.pk),
        lambda: services.return_requisition(ctx, own.pk, comment="no"),
    ):
        with pytest.raises(Forbidden) as caught:
            call()
        assert caught.value.code == "SELF_APPROVAL_NOT_ALLOWED"
    own.refresh_from_db()
    assert own.state == "submitted"
    assert_event("requisitions.requisition.sod_overridden", count=0)


def test_a_technical_admin_may_override_and_it_is_logged(
    ctx_for, tech_admin, company, department, ta_ctx
):
    own = services.create_requisition(ta_ctx, data(department))
    services.submit_requisition(ta_ctx, own.pk)
    req = services.approve_requisition(ta_ctx, own.pk)
    assert req.state == "approved"
    override = Event.objects.get(
        event_type="requisitions.requisition.sod_overridden", subject_id=own.pk
    )
    assert override.payload["override"] == "approvals.override_sod"
    assert override.payload["decision"] == "approved"
    assert override.is_privileged
    approved = Event.objects.get(event_type="requisitions.requisition.approved", subject_id=own.pk)
    assert approved.payload["override"] == "approvals.override_sod"


def test_a_technical_admin_returning_their_own_is_logged_too(ta_ctx, department):
    own = services.create_requisition(ta_ctx, data(department))
    services.submit_requisition(ta_ctx, own.pk)
    services.return_requisition(ta_ctx, own.pk, comment="Self check")
    assert_event("requisitions.requisition.sod_overridden", subject=own, count=1)


def test_a_failed_override_check_rolls_back_the_override_event(
    ctx_for, make_user, company, department
):
    admin = make_user(company=company, roles=["hr_admin"], departments=[department])
    ctx = ctx_for(admin, company)
    own = services.create_requisition(ctx, data(department))
    services.submit_requisition(ctx, own.pk)
    with pytest.raises(Forbidden):
        services.approve_requisition(ctx, own.pk)
    assert_event("requisitions.requisition.sod_overridden", count=0)


# --- return ---


def test_return_needs_a_comment(hr_ctx, submitted):
    for blank in ("", "   ", None):
        with pytest.raises(ValidationFailed) as caught:
            services.return_requisition(hr_ctx, submitted.pk, comment=blank)
        assert "comment" in caught.value.field_errors
    submitted.refresh_from_db()
    assert submitted.state == "submitted"


def test_return_records_the_comment_and_logs(hr_ctx, hr_admin, submitted):
    req = services.return_requisition(hr_ctx, submitted.pk, comment="Cut the budget")
    assert req.state == "returned" and req.decision_note == "Cut the budget"
    assert req.decided_by == hr_admin
    event = Event.objects.get(event_type="requisitions.requisition.returned", subject_id=req.pk)
    assert event.payload["comment"] == "Cut the budget"
    assert event.payload["before"]["state"] == "submitted"
    assert event.payload["after"]["state"] == "returned"


def test_return_runs_twice(hr_ctx, submitted):
    assert_runs_twice(
        lambda: services.return_requisition(hr_ctx, submitted.pk, comment="Why"),
        code="STATE_NOT_ALLOWED",
        model=Requisition,
    )
    assert_event("requisitions.requisition.returned", count=1)


def test_return_uses_a_row_lock(hr_ctx, submitted):
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as queries:
        services.return_requisition(hr_ctx, submitted.pk, comment="Why")
    assert any("FOR UPDATE" in q["sql"] for q in queries.captured_queries)


# --- close ---


def test_close_an_approved_requisition(hr_ctx, submitted):
    services.approve_requisition(hr_ctx, submitted.pk, note="OK")
    req = services.close_requisition(hr_ctx, submitted.pk, comment="Hired elsewhere")
    assert req.state == "closed" and req.decision_note == "OK"
    event = Event.objects.get(event_type="requisitions.requisition.closed", subject_id=req.pk)
    assert event.payload["before"] == {"state": "approved"}
    assert event.payload["after"] == {"state": "closed"}
    assert event.payload["comment"] == "Hired elsewhere"


def test_close_runs_twice(hr_ctx, submitted):
    services.approve_requisition(hr_ctx, submitted.pk)
    assert_runs_twice(
        lambda: services.close_requisition(hr_ctx, submitted.pk),
        code="STATE_NOT_ALLOWED",
        model=Requisition,
    )
    assert_event("requisitions.requisition.closed", count=1)


def test_close_uses_a_row_lock(hr_ctx, submitted):
    from django.test.utils import CaptureQueriesContext

    services.approve_requisition(hr_ctx, submitted.pk)
    with CaptureQueriesContext(connection) as queries:
        services.close_requisition(hr_ctx, submitted.pk)
    assert any("FOR UPDATE" in q["sql"] for q in queries.captured_queries)


def test_close_needs_the_approve_key(hr_ctx, hm_ctx, submitted):
    services.approve_requisition(hr_ctx, submitted.pk)
    with pytest.raises(Forbidden):
        services.close_requisition(hm_ctx, submitted.pk)


# --- every transition ---

STATES = ["draft", "submitted", "approved", "returned", "closed"]
ACTIONS = {
    "submit": lambda ctxs, pk: services.submit_requisition(ctxs["hm"], pk),
    "approve": lambda ctxs, pk: services.approve_requisition(ctxs["hr"], pk),
    "return": lambda ctxs, pk: services.return_requisition(ctxs["hr"], pk, comment="Please fix"),
    "close": lambda ctxs, pk: services.close_requisition(ctxs["hr"], pk),
}
LEGAL = {
    ("draft", "submit"): "submitted",
    ("returned", "submit"): "submitted",
    ("submitted", "approve"): "approved",
    ("submitted", "return"): "returned",
    ("approved", "close"): "closed",
}


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("action", list(ACTIONS))
def test_every_state_action_pair(state, action, hm, hm_ctx, hr_ctx, company, department):
    number = None if state == "draft" else "REQ-VDTC-2026-0099"
    decided = state in ("approved", "returned", "closed")
    req = RequisitionFactory(
        company=company,
        department=department,
        raised_by=hm,
        state=state,
        number=number,
        decided_by=None if not decided else hr_ctx.user,
        decided_at=None if not decided else dt.datetime.now(dt.UTC),
    )
    ctxs = {"hm": hm_ctx, "hr": hr_ctx}
    expected = LEGAL.get((state, action))
    if expected is None:
        with pytest.raises(StateNotAllowed) as caught:
            ACTIONS[action](ctxs, req.pk)
        assert caught.value.code == "STATE_NOT_ALLOWED"
        req.refresh_from_db()
        assert req.state == state
        assert Event.objects.filter(subject_id=req.pk).count() == 0
    else:
        assert ACTIONS[action](ctxs, req.pk).state == expected


def test_the_number_year_follows_the_ist_calendar_at_the_year_end(hm_ctx, department):
    """18:00 UTC on 31 December is 23:30 IST (still 2025); 19:00 UTC is 00:30 IST on 1 January."""
    import time_machine

    for moment, year in (
        (dt.datetime(2025, 12, 31, 18, 0, tzinfo=dt.UTC), 2025),
        (dt.datetime(2025, 12, 31, 19, 0, tzinfo=dt.UTC), 2026),
    ):
        with time_machine.travel(moment, tick=False):
            req = services.create_requisition(hm_ctx, data(department))
            req = services.submit_requisition(hm_ctx, req.pk)
        assert req.number == f"REQ-VDTC-{year}-0001", (moment, req.number)
