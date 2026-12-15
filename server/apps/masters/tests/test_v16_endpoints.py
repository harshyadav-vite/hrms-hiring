"""V1.6 masters endpoints (U44): answer-list items, skills not in the list, skills bulk-create."""

import pytest

from apps.jobs.factories import JobPostFactory
from apps.masters import services
from apps.masters.kinds import KINDS
from apps.masters.models import AnswerList, AnswerListItem, Skill
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc/masters"


@pytest.fixture
def ctx(company, hr_admin, ctx_for):
    return ctx_for(hr_admin, company)


@pytest.fixture
def alist(ctx):
    return services.create(ctx, KINDS["answer-lists"], {"name": "Notice period"})


def put_items(api, user, alist, items, **extra):
    return api(user).put(
        f"{BASE}/answer-lists/{alist.pk}/items", {"items": items, **extra}, format="json"
    )


def labels(resp):
    return [i["label"] for i in resp.json()["items"]]


# --- answer-list items -----------------------------------------------------------------------------


def test_items_permission_matrix(alist, hr_admin, recruiter, hiring_manager, panel_user, outsider):
    url = f"{BASE}/answer-lists/{alist.pk}/items"
    assert_permission_matrix(
        url, "get", allowed=[hr_admin, recruiter, hiring_manager, panel_user], denied=[outsider]
    )
    assert_permission_matrix(
        url,
        "put",
        allowed=[hr_admin],
        denied=[recruiter, hiring_manager, panel_user, outsider],
        data_factory=lambda u: {"items": [{"label": "Immediate"}]},
    )


def test_items_other_company_denied_and_untouched(api, alist, outsider, other_company):
    client = api(outsider)
    url = f"{BASE}/answer-lists/{alist.pk}/items"
    assert_other_company_denied(client, "get", url)
    assert_other_company_denied(client, "put", url, {"items": [{"label": "x"}]})
    # even through the outsider's own company path the list is not found
    foreign = f"/api/v1/c/vite/masters/answer-lists/{alist.pk}/items"
    assert_problem(client.get(foreign), 404, "NOT_FOUND")
    assert_problem(
        client.put(foreign, {"items": [{"label": "x"}]}, format="json"), 404, "NOT_FOUND"
    )
    assert AnswerListItem.objects.count() == 0


def test_items_other_company_item_id_rejected(api, hr_admin, alist, other_company, ctx):
    foreign_list = AnswerList.objects.create(company=other_company, name="Theirs")
    foreign_item = AnswerListItem.objects.create(
        company=other_company, answer_list=foreign_list, label="Secret", position=0
    )
    resp = put_items(api, hr_admin, alist, [{"id": str(foreign_item.pk), "label": "Mine"}])
    assert "items" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    foreign_item.refresh_from_db()
    assert foreign_item.label == "Secret" and foreign_item.answer_list_id == foreign_list.pk
    # and an item of another list in the same company is refused too
    other_list = services.create(ctx, KINDS["answer-lists"], {"name": "Other"})
    mine = AnswerListItem.objects.create(company=ctx.company, answer_list=other_list, label="A")
    resp = put_items(api, hr_admin, alist, [{"id": str(mine.pk), "label": "A"}])
    assert resp.status_code == 400
    mine.refresh_from_db()
    assert mine.answer_list_id == other_list.pk


def test_items_replace_creates_in_order_and_runs_twice(api, hr_admin, alist):
    first = put_items(
        api, hr_admin, alist, [{"label": "Immediate"}, {"label": "15 days"}, {"label": "30 days"}]
    )
    assert first.status_code == 200
    assert labels(first) == ["Immediate", "15 days", "30 days"]
    assert [i["position"] for i in first.json()["items"]] == [0, 1, 2]
    assert_event("masters.answer_list.items_replaced", count=1)
    ids = [i["id"] for i in first.json()["items"]]
    # same list again: nothing changes, same ids, no second event, updatedAt untouched
    again = put_items(
        api,
        hr_admin,
        alist,
        [{"id": i, "label": label} for i, label in zip(ids, labels(first), strict=True)],
    )
    assert [i["id"] for i in again.json()["items"]] == ids
    assert again.json()["updatedAt"] == first.json()["updatedAt"]
    assert_event("masters.answer_list.items_replaced", count=1)
    assert AnswerListItem.objects.count() == 3
    # labels only, same order: still the same rows
    labels_only = put_items(api, hr_admin, alist, [{"label": label} for label in labels(first)])
    assert [i["id"] for i in labels_only.json()["items"]] == ids
    assert_event("masters.answer_list.items_replaced", count=1)


def test_items_ids_survive_rename_reorder_and_label_matching(api, hr_admin, alist):
    first = put_items(api, hr_admin, alist, [{"label": "A"}, {"label": "B"}, {"label": "C"}])
    a, b, c = first.json()["items"]
    resp = put_items(
        api,
        hr_admin,
        alist,
        [{"id": c["id"], "label": "C renamed"}, {"label": "a"}, {"id": b["id"], "label": "B"}],
    )
    got = {i["label"]: i["id"] for i in resp.json()["items"]}
    assert list(got) == ["C renamed", "A", "B"] or labels(resp) == ["C renamed", "a", "B"]
    assert resp.json()["items"][0]["id"] == c["id"]  # renamed + moved, same id
    assert resp.json()["items"][1]["id"] == a["id"]  # matched by label, any case
    assert resp.json()["items"][2]["id"] == b["id"]
    assert AnswerListItem.objects.count() == 3


def test_items_swap_names_in_one_save(api, hr_admin, alist):
    first = put_items(api, hr_admin, alist, [{"label": "One"}, {"label": "Two"}])
    one, two = first.json()["items"]
    swapped = put_items(
        api, hr_admin, alist, [{"id": one["id"], "label": "Two"}, {"id": two["id"], "label": "One"}]
    )
    assert swapped.status_code == 200, swapped.content
    assert labels(swapped) == ["Two", "One"]
    assert [i["id"] for i in swapped.json()["items"]] == [one["id"], two["id"]]


def test_items_removed_when_not_sent_and_event_payload(api, hr_admin, alist):
    put_items(api, hr_admin, alist, [{"label": "A"}, {"label": "B"}, {"label": "C"}])
    resp = put_items(api, hr_admin, alist, [{"label": "C"}, {"label": "D"}])
    assert labels(resp) == ["C", "D"]
    assert AnswerListItem.objects.filter(answer_list=alist).count() == 2
    event = Event.objects.filter(event_type="masters.answer_list.items_replaced").latest(
        "occurred_at"
    )
    assert event.payload["before"] == {"items": ["A", "B", "C"]}
    assert event.payload["after"] == {"items": ["C", "D"]}
    assert event.payload["added"] == 1 and event.payload["removed"] == 2
    empty = put_items(api, hr_admin, alist, [])
    assert empty.json()["items"] == [] and AnswerListItem.objects.count() == 0


def test_items_validation(api, hr_admin, alist):
    for bad, fragment in (
        ([{"label": ""}], "empty"),
        ([{"label": "   "}], "empty"),
        ([{"label": "x" * 201}], "too long"),
        ([{"label": "Dup"}, {"label": "dup"}], "repeats"),
        ([{"label": "A", "id": "not-a-uuid"}], "unknown id"),
    ):
        resp = put_items(api, hr_admin, alist, bad)
        errors = assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]["items"]
        assert any(fragment in e for e in errors), (bad, errors)
    assert put_items(api, hr_admin, alist, [{"label": "x" * 200}]).status_code == 200
    assert AnswerListItem.objects.count() == 1  # the failures changed nothing


def test_items_limit_is_100(api, hr_admin, alist):
    ok = put_items(api, hr_admin, alist, [{"label": f"Item {i}"} for i in range(100)])
    assert ok.status_code == 200 and len(ok.json()["items"]) == 100
    over = put_items(api, hr_admin, alist, [{"label": f"Item {i}"} for i in range(101)])
    assert_problem(over, 400, "TOO_MANY_ITEMS")
    assert AnswerListItem.objects.count() == 100
    huge = put_items(api, hr_admin, alist, [{"label": f"I{i}"} for i in range(600)])
    assert_problem(huge, 400, "TOO_MANY_ITEMS")
    assert (
        api(hr_admin)
        .put(f"{BASE}/answer-lists/{alist.pk}/items", {"items": "nope"}, format="json")
        .status_code
        == 400
    )
    assert (
        api(hr_admin).put(f"{BASE}/answer-lists/{alist.pk}/items", {}, format="json").status_code
        == 400
    )


def test_items_stale_write_and_updated_at_bump(api, hr_admin, alist):
    first = put_items(api, hr_admin, alist, [{"label": "A"}])
    stamp = first.json()["updatedAt"]
    second = put_items(
        api, hr_admin, alist, [{"label": "A"}, {"label": "B"}], expectedUpdatedAt=stamp
    )
    assert second.status_code == 200 and second.json()["updatedAt"] != stamp
    stale = put_items(api, hr_admin, alist, [{"label": "Z"}], expectedUpdatedAt=stamp)
    assert_problem(stale, 409, "STALE_WRITE")
    assert labels(api(hr_admin).get(f"{BASE}/answer-lists/{alist.pk}/items")) == ["A", "B"]


def test_items_show_in_list_payload_and_survive_deactivate(api, hr_admin, alist):
    put_items(api, hr_admin, alist, [{"label": "A"}, {"label": "B"}])
    row = api(hr_admin).get(f"{BASE}/answer-lists/{alist.pk}").json()
    assert row["itemCount"] == 2
    listed = api(hr_admin).get(f"{BASE}/answer-lists").json()["results"][0]
    assert listed["itemCount"] == 2
    api(hr_admin).post(
        f"{BASE}/answer-lists/{alist.pk}/deactivate", {"reason": "Old"}, format="json"
    )
    assert len(api(hr_admin).get(f"{BASE}/answer-lists/{alist.pk}/items").json()["items"]) == 2


def test_items_endpoint_only_exists_for_kinds_with_children(api, hr_admin, ctx):
    skill = services.create(ctx, KINDS["skills"], {"name": "Excel"})
    assert_problem(api(hr_admin).get(f"{BASE}/skills/{skill.pk}/items"), 404, "NOT_FOUND")
    assert_problem(
        api(hr_admin).get(f"{BASE}/answer-lists/{ctx.company.pk}/items"), 404, "NOT_FOUND"
    )


def test_items_unknown_list_is_404(api, hr_admin, company):
    import uuid

    url = f"{BASE}/answer-lists/{uuid.uuid4()}/items"
    assert_problem(api(hr_admin).get(url), 404, "NOT_FOUND")
    assert_problem(api(hr_admin).put(url, {"items": []}, format="json"), 404, "NOT_FOUND")


# --- skills not in the list --------------------------------------------------------------------------


def job(company, skills, **kw):
    return JobPostFactory(company=company, skills=skills, **kw)


def test_unlisted_permission_matrix(
    hr_admin, recruiter, hiring_manager, panel_user, outsider, company
):
    assert_permission_matrix(
        f"{BASE}/skills/unlisted",
        "get",
        allowed=[hr_admin, recruiter, hiring_manager, panel_user],
        denied=[outsider],
    )


def test_unlisted_computation(api, hr_admin, ctx, company):
    Skill.objects.create(company=company, name="MS Excel")
    off = Skill.objects.create(company=company, name="Tally", status="inactive")
    job(company, ["ms excel", "Communication", "  Attention   to detail "], state="published")
    job(company, ["Communication", "Tally", "COMMUNICATION"], state="draft")  # dup inside one job
    job(company, ["Only on archived"], state="archived")
    resp = api(hr_admin).get(f"{BASE}/skills/unlisted")
    assert resp.status_code == 200
    body = resp.json()
    got = {r["name"]: r["jobs"] for r in body["results"]}
    # "MS Excel" is listed (any case); "Tally" is listed but inactive: counts as not in the list
    assert got == {"Communication": 2, "Tally": 1, "Attention to detail": 1}
    assert [r["name"] for r in body["results"]][0] == "Communication"
    assert body["count"] == 3 and body["truncated"] is False
    assert all(r["lastUsedAt"] for r in body["results"])
    assert off.status == "inactive"


def test_unlisted_excludes_other_companies(api, hr_admin, company, other_company):
    job(other_company, ["Secret foreign skill"], state="published")
    job(company, ["Mine"], state="published")
    names = [r["name"] for r in api(hr_admin).get(f"{BASE}/skills/unlisted").json()["results"]]
    assert names == ["Mine"]
    # a foreign skill row does not hide a local one
    Skill.objects.create(company=other_company, name="Mine")
    names = [r["name"] for r in api(hr_admin).get(f"{BASE}/skills/unlisted").json()["results"]]
    assert names == ["Mine"]


def test_unlisted_ignores_junk(api, hr_admin, company):
    job(company, ["", "   ", None, 5, {"a": 1}, "Real"], state="published")
    job(company, [], state="published")  # no skills at all: not even read
    names = [r["name"] for r in api(hr_admin).get(f"{BASE}/skills/unlisted").json()["results"]]
    assert names == ["Real"]


def test_unlisted_name_cap_sets_truncated(api, hr_admin, company, monkeypatch):
    from apps.masters import selectors

    for _ in range(3):
        job(company, [f"Skill {i}" for i in range(30)] + ["Extra"])
    monkeypatch.setattr(selectors, "UNLISTED_SKILLS_MAX", 10)
    body = api(hr_admin).get(f"{BASE}/skills/unlisted").json()
    assert len(body["results"]) == 10 and body["truncated"] is True and body["count"] == 31


def test_unlisted_reads_only_the_newest_jobs(api, hr_admin, company, monkeypatch):
    from apps.jobs.models import JobPost
    from apps.masters import selectors

    old = job(company, ["Old skill"], state="published")
    JobPost.objects.filter(pk=old.pk).update(updated_at="2020-01-01T00:00:00Z")
    job(company, ["New skill"], state="published")
    monkeypatch.setattr(selectors, "UNLISTED_JOBS_MAX", 1)
    body = api(hr_admin).get(f"{BASE}/skills/unlisted").json()
    assert [r["name"] for r in body["results"]] == ["New skill"]
    assert body["truncated"] is True
    monkeypatch.setattr(selectors, "UNLISTED_JOBS_MAX", 2)
    body = api(hr_admin).get(f"{BASE}/skills/unlisted").json()
    assert body["count"] == 2 and body["truncated"] is False


def test_unlisted_names_only_for_people_who_can_manage(api, hr_admin, recruiter, company):
    job(company, ["Secretive skill", "Tally"], state="published")
    viewer = api(recruiter).get(f"{BASE}/skills/unlisted")
    assert viewer.status_code == 200
    assert viewer.json() == {"count": 2, "truncated": False, "results": []}
    manager = api(hr_admin).get(f"{BASE}/skills/unlisted").json()
    assert manager["count"] == 2 and len(manager["results"]) == 2


# --- skills bulk create ---------------------------------------------------------------------------------


def bulk(api, user, names):
    return api(user).post(f"{BASE}/skills/bulk-create", {"names": names}, format="json")


def test_bulk_create_permission_matrix(
    hr_admin, recruiter, hiring_manager, panel_user, outsider, company
):
    assert_permission_matrix(
        f"{BASE}/skills/bulk-create",
        "post",
        allowed=[hr_admin],
        denied=[recruiter, hiring_manager, panel_user, outsider],
        data_factory=lambda u: {"names": ["x"]},
    )


def test_bulk_create_outcomes_and_runs_twice(api, hr_admin, ctx, company):
    Skill.objects.create(company=company, name="Active one")
    Skill.objects.create(company=company, name="Off one", status="inactive")
    names = ["Brand new", "ACTIVE ONE", "off one", "  ", "x" * 61, "brand NEW", "Another"]
    first = bulk(api, hr_admin, names)
    assert first.status_code == 200, first.content
    body = first.json()
    assert [r["outcome"] for r in body["results"]] == [
        "created", "exists", "reactivated", "invalid", "invalid", "exists", "created",
    ]  # fmt: skip
    assert (body["created"], body["reactivated"], body["exists"], body["invalid"]) == (2, 1, 2, 2)
    assert Skill.objects.filter(company=company, status="active").count() == 4
    assert_event("masters.skill.created", count=2)  # the two Skill rows seeded above have none
    assert_event("masters.skill.activated", count=1)
    assert_event("masters.skill.bulk_added", count=1)
    # runs twice: nothing more is created or reactivated
    second = bulk(api, hr_admin, names).json()
    assert (second["created"], second["reactivated"]) == (0, 0)
    assert Skill.objects.filter(company=company).count() == 4
    assert_event("masters.skill.created", count=2)
    assert_event("masters.skill.bulk_added", count=1)  # the repeat changed nothing: no new event


def test_bulk_create_limits_and_shape(api, hr_admin, company):
    assert bulk(api, hr_admin, [f"S{i}" for i in range(100)]).json()["created"] == 100
    assert_problem(bulk(api, hr_admin, [f"T{i}" for i in range(101)]), 400, "TOO_MANY_ROWS")
    assert Skill.objects.count() == 100
    assert_problem(bulk(api, hr_admin, []), 400, "VALIDATION_ERROR")
    assert api(hr_admin).post(f"{BASE}/skills/bulk-create", {}, format="json").status_code == 400
    assert (
        api(hr_admin).post(f"{BASE}/skills/bulk-create", {"names": "x"}, format="json").status_code
        == 400
    )
    assert (
        api(hr_admin)
        .post(f"{BASE}/skills/bulk-create", {"names": [{"a": 1}]}, format="json")
        .status_code
        == 400
    )
    assert_problem(bulk(api, hr_admin, [f"U{i}" for i in range(501)]), 400, "TOO_MANY_ROWS")


def test_bulk_create_only_touches_own_company(api, hr_admin, company, other_company):
    theirs = Skill.objects.create(company=other_company, name="Shared name", status="inactive")
    body = bulk(api, hr_admin, ["Shared name"]).json()
    assert body["created"] == 1  # own company has none: a new row, theirs stays off
    theirs.refresh_from_db()
    assert theirs.status == "inactive"
    assert Skill.objects.filter(company=company, name="Shared name").exists()


def test_add_to_list_clears_the_unlisted_row(api, hr_admin, company):
    job(company, ["Brand new", "Tally"], state="published")
    before = api(hr_admin).get(f"{BASE}/skills/unlisted").json()
    assert before["count"] == 2
    bulk(api, hr_admin, [r["name"] for r in before["results"]])
    after = api(hr_admin).get(f"{BASE}/skills/unlisted").json()
    assert after["count"] == 0 and after["results"] == []


# --- answer lists through the generic bulk endpoints --------------------------------------------------


def test_bulk_deactivate_answer_lists_by_filter_and_ids(api, hr_admin, ctx, other_company):
    for name in ("Notice period", "Notice type", "Experience"):
        services.create(ctx, KINDS["answer-lists"], {"name": name})
    foreign = AnswerList.objects.create(company=other_company, name="Notice foreign")
    resp = api(hr_admin).post(
        f"{BASE}/answer-lists/bulk/deactivate",
        {"filter": {"search": "notice"}, "reason": "Retired lists"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["succeeded"] == 2
    assert AnswerList.objects.filter(company=ctx.company, status="inactive").count() == 2
    foreign.refresh_from_db()
    assert foreign.status == "active"
    again = (
        api(hr_admin)
        .post(
            f"{BASE}/answer-lists/bulk/deactivate",
            {"filter": {"search": "notice"}, "reason": "Retired lists"},
            format="json",
        )
        .json()
    )
    assert (again["succeeded"], again["failed"]) == (0, 2)  # already inactive: refused, no change
    back = api(hr_admin).post(
        f"{BASE}/answer-lists/bulk/activate", {"filter": {"status": "inactive"}}, format="json"
    )
    assert back.status_code == 200
    assert AnswerList.objects.filter(company=ctx.company, status="inactive").count() == 0
