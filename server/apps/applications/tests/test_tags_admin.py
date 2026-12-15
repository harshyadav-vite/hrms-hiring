"""Applicant tags admin (U56 C2): rename, merge, switch off and on; add-tag rules; suggestions."""

import uuid

import pytest

from apps.applications.factories import ApplicationFactory, ApplicationTagFactory, TagFactory
from apps.applications.models import ApplicationTag, Tag
from apps.applications.tests.conftest import BASE
from core.models import Event
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def admin_url(*parts):
    return "/".join([f"{BASE}/tags", *map(str, parts)])


def patch(client, tag, data, **extra):
    return client.patch(admin_url(tag.pk), data, format="json", **extra)


def post(client, tag, action, data=None, **extra):
    return client.post(admin_url(tag.pk, action), data or {}, format="json", **extra)


def events(event_type):
    # Events are append-only and survive the migration test's committed run: look only at
    # events of companies that still exist in this test.
    from apps.companies.models import Company

    return Event.objects.filter(event_type=event_type, company_id__in=Company.objects.values("pk"))


def link(tag, count=1, company=None):
    """``count`` applications (of the tag's company) carrying the tag."""
    apps = []
    for _ in range(count):
        application = ApplicationFactory(job_post__company=company or tag.company)
        ApplicationTag.objects.create(application=application, tag=tag)
        apps.append(application)
    return apps


# --- permissions -------------------------------------------------------------------------------


def test_only_the_manage_key_opens_the_admin_endpoints(
    company, hr_admin, recruiter, hiring_manager, panel_user, tech_admin, outsider
):
    tag = TagFactory(company=company)
    target = TagFactory(company=company)
    cases = [
        ("get", admin_url("admin"), None),
        ("patch", admin_url(tag.pk), {"name": "Renamed"}),
        ("post", admin_url(tag.pk, "merge"), {"targetId": str(target.pk)}),
        ("post", admin_url(tag.pk, "deactivate"), {"reason": "Not used any more"}),
        ("post", admin_url(tag.pk, "activate"), None),
    ]
    for method, url, data in cases:
        assert_permission_matrix(
            url,
            method,
            allowed=[hr_admin, tech_admin],
            denied=[recruiter, hiring_manager, panel_user],
            data_factory=(lambda _u, d=data: d) if data else None,
        )
    # (state may have changed under the allowed calls; the outsider is refused on every route)
    for method, url, data in cases:
        assert_other_company_denied(_client(outsider), method, url, data)


def _client(user):
    from core.testing.clients import client_for

    return client_for(user)


def test_manage_key_is_held_by_hr_admin_not_recruiter():
    from apps.applications import permissions

    assert "applications.tags.manage" in permissions.ROLE_GRANTS["hr_admin"]
    assert "applications.tags.manage" not in permissions.ROLE_GRANTS["recruiter"]
    assert "applications.tags.manage" not in permissions.ROLE_GRANTS["hiring_manager"]


def test_signed_out_is_refused(company):
    from rest_framework.test import APIClient

    tag = TagFactory(company=company)
    assert APIClient().get(admin_url("admin")).status_code == 401
    assert APIClient().patch(admin_url(tag.pk), {"name": "x"}, format="json").status_code == 401


# --- list --------------------------------------------------------------------------------------


def test_admin_list_has_every_tag_with_uses_status_and_merged_into(
    company, other_company, hr_admin, api
):
    keep = TagFactory(company=company, name="Keep")
    off = TagFactory(company=company, name="Off", status="inactive", deactivation_reason="Old")
    gone = TagFactory(company=company, name="Gone", status="inactive", merged_into=keep)
    link(keep, 2)
    TagFactory(company=other_company, name="Elsewhere")
    resp = api(hr_admin).get(admin_url("admin"))
    assert resp.status_code == 200, resp.content
    rows = {r["name"]: r for r in resp.json()["results"]}
    assert set(rows) == {"Keep", "Off", "Gone"}
    assert rows["Keep"]["uses"] == 2 and rows["Keep"]["status"] == "active"
    assert rows["Off"]["status"] == "inactive" and rows["Off"]["deactivationReason"] == "Old"
    assert rows["Gone"]["mergedInto"] == {"id": str(keep.pk), "name": "Keep"}
    assert set(rows["Keep"]) == {
        "id",
        "name",
        "uses",
        "status",
        "mergedInto",
        "deactivatedAt",
        "deactivationReason",
        "createdAt",
        "updatedAt",
    }
    assert off.pk and gone.pk


def test_admin_list_search_status_filter_and_sort(company, hr_admin, api):
    TagFactory(company=company, name="alpha")
    busy = TagFactory(company=company, name="Beta")
    TagFactory(company=company, name="gamma", status="inactive")
    link(busy, 3)
    client = api(hr_admin)
    names = [r["name"] for r in client.get(admin_url("admin")).json()["results"]]
    assert names == ["alpha", "Beta", "gamma"]  # case-insensitive name order
    found = client.get(admin_url("admin") + "?search=bet").json()["results"]
    assert [r["name"] for r in found] == ["Beta"]
    inactive = client.get(admin_url("admin") + "?status=inactive").json()["results"]
    assert [r["name"] for r in inactive] == ["gamma"]
    by_uses = client.get(admin_url("admin") + "?sort=-uses").json()["results"]
    assert by_uses[0]["name"] == "Beta"
    assert client.get(admin_url("admin") + "?status=bogus").status_code == 400


# --- rename ------------------------------------------------------------------------------------


def test_rename_changes_the_name_for_every_linked_application(company, hr_admin, api):
    tag = TagFactory(company=company, name="Strong fit")
    [application] = link(tag)
    resp = patch(api(hr_admin), tag, {"name": "  Very   strong fit "})
    assert resp.status_code == 200, resp.content
    assert resp.json()["name"] == "Very strong fit" and resp.json()["uses"] == 1
    tag.refresh_from_db()
    assert tag.name == "Very strong fit"
    assert ApplicationTag.objects.get(application=application).tag_id == tag.pk
    [event] = events("applications.tag.renamed")
    assert event.payload["before"] == {"name": "Strong fit"}
    assert event.payload["after"] == {"name": "Very strong fit"}


def test_rename_runs_twice_without_a_second_event(company, hr_admin, api):
    tag = TagFactory(company=company, name="Before")
    client = api(hr_admin)
    assert patch(client, tag, {"name": "After"}).status_code == 200
    assert patch(client, tag, {"name": "After"}).status_code == 200
    assert events("applications.tag.renamed").count() == 1
    assert Tag.objects.filter(company=company).count() == 1


def test_rename_replay_with_the_same_idempotency_key(company, hr_admin, api):
    tag = TagFactory(company=company, name="Before")
    client = api(hr_admin)
    for _ in range(2):
        resp = patch(client, tag, {"name": "After"}, HTTP_IDEMPOTENCY_KEY="u56-rename-0001")
        assert resp.status_code == 200
    assert events("applications.tag.renamed").count() == 1


def test_rename_to_a_name_that_differs_only_by_case_is_refused(company, hr_admin, api):
    TagFactory(company=company, name="Keen")
    other = TagFactory(company=company, name="Sharp")
    body = assert_problem(patch(api(hr_admin), other, {"name": "KEEN"}), 400, "TAG_NAME_TAKEN")
    assert body["fieldErrors"]["name"]


def test_rename_may_change_only_the_case_of_its_own_name(company, hr_admin, api):
    tag = TagFactory(company=company, name="keen")
    assert patch(api(hr_admin), tag, {"name": "Keen"}).status_code == 200
    tag.refresh_from_db()
    assert tag.name == "Keen"


def test_rename_is_refused_into_a_merged_tags_reserved_name(company, hr_admin, api):
    target = TagFactory(company=company, name="Target")
    TagFactory(company=company, name="Old", status="inactive", merged_into=target)
    mine = TagFactory(company=company, name="Mine")
    assert_problem(patch(api(hr_admin), mine, {"name": "old"}), 400, "TAG_NAME_TAKEN")


def test_rename_validation(company, hr_admin, api):
    tag = TagFactory(company=company, name="Fine")
    client = api(hr_admin)
    assert_problem(patch(client, tag, {"name": "  "}), 400, "VALIDATION_ERROR")
    assert_problem(patch(client, tag, {"name": "x" * 61}), 400, "VALIDATION_ERROR")
    assert_problem(patch(client, tag, {"name": "x" * 60 + "y" * 500}), 400, "VALIDATION_ERROR")
    assert patch(client, tag, {"name": "y" * 60}).status_code == 200
    assert patch(client, tag, {}).status_code == 400


def test_rename_ignores_mass_assigned_fields(company, other_company, hr_admin, api):
    tag = TagFactory(company=company, name="Safe")
    resp = patch(
        api(hr_admin),
        tag,
        {
            "name": "Safer",
            "status": "inactive",
            "company": str(other_company.pk),
            "mergedInto": str(tag.pk),
        },
    )
    assert resp.status_code == 200
    tag.refresh_from_db()
    assert tag.company_id == company.pk and tag.status == "active" and tag.merged_into_id is None


def test_rename_of_another_companys_tag_is_not_found(company, other_company, hr_admin, api):
    foreign = TagFactory(company=other_company, name="Foreign")
    assert_problem(patch(api(hr_admin), foreign, {"name": "Mine now"}), 404, "NOT_FOUND")
    foreign.refresh_from_db()
    assert foreign.name == "Foreign"
    assert_problem(
        api(hr_admin).patch(admin_url(uuid.uuid4()), {"name": "x"}, format="json"), 404, "NOT_FOUND"
    )


# --- merge -------------------------------------------------------------------------------------


def test_merge_moves_links_drops_doubles_and_keeps_the_source_as_a_merged_row(
    company, hr_admin, api
):
    source = TagFactory(company=company, name="Keen")
    target = TagFactory(company=company, name="Sharp")
    only_source, both = link(source, 2)
    ApplicationTag.objects.create(application=both, tag=target)
    (only_target,) = link(target)
    resp = post(api(hr_admin), source, "merge", {"targetId": str(target.pk)})
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["status"] == "inactive" and body["mergedInto"] == {
        "id": str(target.pk),
        "name": "Sharp",
    }
    assert Tag.objects.filter(company=company).count() == 2  # nothing deleted
    assert set(target.application_tags.values_list("application_id", flat=True)) == {
        only_source.pk,
        both.pk,
        only_target.pk,
    }
    assert source.application_tags.count() == 0
    source.refresh_from_db()
    assert source.merged_into_id == target.pk and source.status == "inactive"
    assert source.deactivated_at is not None and source.deactivated_by is not None
    [event] = events("applications.tag.merged")
    assert event.subject_id == target.pk and event.company_id == company.pk
    assert event.payload["moved"] == 1 and event.payload["dropped"] == 1
    assert event.payload["source"] == "Keen" and event.payload["target"] == "Sharp"
    assert event.payload["after"]["mergedInto"] == str(target.pk)
    assert event.ip is not None or event.source == "api"


def test_merge_runs_twice_is_a_conflict_and_changes_nothing(company, hr_admin, api):
    source = TagFactory(company=company, name="A")
    target = TagFactory(company=company, name="B")
    link(source, 2)
    client = api(hr_admin)
    assert post(client, source, "merge", {"targetId": str(target.pk)}).status_code == 200
    again = post(client, source, "merge", {"targetId": str(target.pk)})
    assert_problem(again, 409, "TAG_ALREADY_MERGED")
    assert target.application_tags.count() == 2
    assert events("applications.tag.merged").count() == 1


def test_merge_replay_with_the_same_idempotency_key(company, hr_admin, api):
    source = TagFactory(company=company, name="A")
    target = TagFactory(company=company, name="B")
    client = api(hr_admin)
    for _ in range(2):
        resp = post(
            client,
            source,
            "merge",
            {"targetId": str(target.pk)},
            HTTP_IDEMPOTENCY_KEY="u56-merge-0001",
        )
        assert resp.status_code == 200
    assert events("applications.tag.merged").count() == 1


def test_merge_target_in_another_company_is_refused(company, other_company, hr_admin, api):
    source = TagFactory(company=company, name="A")
    foreign = TagFactory(company=other_company, name="B")
    link(source)
    assert_problem(
        post(api(hr_admin), source, "merge", {"targetId": str(foreign.pk)}),
        400,
        "TAG_TARGET_INVALID",
    )
    source.refresh_from_db()
    assert source.merged_into_id is None and source.status == "active"
    assert foreign.application_tags.count() == 0
    # An unknown target answers the same way (no existence oracle for other companies' ids).
    unknown = post(api(hr_admin), source, "merge", {"targetId": str(uuid.uuid4())})
    assert_problem(unknown, 400, "TAG_TARGET_INVALID")


def test_merge_source_in_another_company_is_not_found(company, other_company, hr_admin, api):
    foreign = TagFactory(company=other_company, name="Foreign")
    mine = TagFactory(company=company, name="Mine")
    assert_problem(
        post(api(hr_admin), foreign, "merge", {"targetId": str(mine.pk)}), 404, "NOT_FOUND"
    )
    foreign.refresh_from_db()
    assert foreign.merged_into_id is None


def test_merge_into_itself_or_an_inactive_tag_is_refused(company, hr_admin, api):
    tag = TagFactory(company=company, name="A")
    off = TagFactory(company=company, name="Off", status="inactive")
    client = api(hr_admin)
    assert_problem(post(client, tag, "merge", {"targetId": str(tag.pk)}), 400, "TAG_MERGE_SAME")
    assert_problem(
        post(client, tag, "merge", {"targetId": str(off.pk)}), 400, "TAG_TARGET_INACTIVE"
    )
    assert post(client, tag, "merge", {}).status_code == 400
    assert post(client, tag, "merge", {"targetId": "not-a-uuid"}).status_code == 400


def test_merging_a_tag_that_others_were_merged_into_repoints_them(company, hr_admin, api):
    a = TagFactory(company=company, name="A")
    b = TagFactory(company=company, name="B")
    c = TagFactory(company=company, name="C")
    client = api(hr_admin)
    assert post(client, a, "merge", {"targetId": str(b.pk)}).status_code == 200
    assert post(client, b, "merge", {"targetId": str(c.pk)}).status_code == 200
    a.refresh_from_db()
    b.refresh_from_db()
    assert a.merged_into_id == c.pk and b.merged_into_id == c.pk  # no chain


def test_opposite_merges_cannot_both_succeed(company, hr_admin, api):
    a = TagFactory(company=company, name="A")
    b = TagFactory(company=company, name="B")
    client = api(hr_admin)
    assert post(client, a, "merge", {"targetId": str(b.pk)}).status_code == 200
    # b is active, a is now merged (inactive): the reverse merge is refused
    assert_problem(post(client, b, "merge", {"targetId": str(a.pk)}), 400, "TAG_TARGET_INACTIVE")


def test_merge_of_a_switched_off_source_keeps_its_switch_off_details(company, hr_admin, api):
    source = TagFactory(company=company, name="A")
    target = TagFactory(company=company, name="B")
    client = api(hr_admin)
    assert post(client, source, "deactivate", {"reason": "Not used"}).status_code == 200
    assert post(client, source, "merge", {"targetId": str(target.pk)}).status_code == 200
    source.refresh_from_db()
    assert source.status == "inactive" and source.merged_into_id == target.pk


# --- deactivate / activate ---------------------------------------------------------------------


def test_deactivate_and_activate_with_reason_and_events(company, hr_admin, api):
    tag = TagFactory(company=company, name="Seasonal")
    client = api(hr_admin)
    resp = post(client, tag, "deactivate", {"reason": "  Not   used any more "})
    assert resp.status_code == 200, resp.content
    assert resp.json()["status"] == "inactive"
    assert resp.json()["deactivationReason"] == "Not used any more"
    tag.refresh_from_db()
    assert tag.deactivated_by is not None and tag.deactivated_at is not None
    [off] = events("applications.tag.deactivated")
    assert off.payload["reason"] == "Not used any more"
    on = post(client, tag, "activate")
    assert on.status_code == 200 and on.json()["status"] == "active"
    tag.refresh_from_db()
    assert tag.deactivated_at is None and tag.deactivation_reason == ""
    assert events("applications.tag.activated").count() == 1


def test_deactivate_runs_twice_is_a_conflict(company, hr_admin, api):
    tag = TagFactory(company=company, name="Seasonal")
    client = api(hr_admin)
    assert post(client, tag, "deactivate", {"reason": "Not needed"}).status_code == 200
    assert_problem(
        post(client, tag, "deactivate", {"reason": "Not needed"}), 409, "STATE_NOT_ALLOWED"
    )
    assert events("applications.tag.deactivated").count() == 1


def test_activate_runs_twice_is_a_conflict(company, hr_admin, api):
    tag = TagFactory(company=company, name="Seasonal", status="inactive")
    client = api(hr_admin)
    assert post(client, tag, "activate").status_code == 200
    assert_problem(post(client, tag, "activate"), 409, "STATE_NOT_ALLOWED")
    assert events("applications.tag.activated").count() == 1


def test_a_merged_tag_cannot_be_switched_on(company, hr_admin, api):
    source = TagFactory(company=company, name="A")
    target = TagFactory(company=company, name="B")
    client = api(hr_admin)
    post(client, source, "merge", {"targetId": str(target.pk)})
    assert_problem(post(client, source, "activate"), 409, "TAG_ALREADY_MERGED")


def test_deactivate_needs_a_typed_reason(company, hr_admin, api):
    tag = TagFactory(company=company, name="Seasonal")
    client = api(hr_admin)
    assert_problem(post(client, tag, "deactivate", {"reason": " "}), 400, "VALIDATION_ERROR")
    assert_problem(post(client, tag, "deactivate", {"reason": "ab"}), 400, "VALIDATION_ERROR")
    assert_problem(post(client, tag, "deactivate", {"reason": "x" * 501}), 400, "VALIDATION_ERROR")
    assert_problem(post(client, tag, "deactivate"), 400, "VALIDATION_ERROR")
    tag.refresh_from_db()
    assert tag.status == "active"


def test_deactivate_and_activate_of_another_companys_tag_are_not_found(
    company, other_company, hr_admin, api
):
    foreign = TagFactory(company=other_company, name="Foreign")
    client = api(hr_admin)
    assert_problem(post(client, foreign, "deactivate", {"reason": "Not mine"}), 404, "NOT_FOUND")
    assert_problem(post(client, foreign, "activate"), 404, "NOT_FOUND")
    foreign.refresh_from_db()
    assert foreign.status == "active"


# --- adding tags to applications ---------------------------------------------------------------


def add(client, application, name, **extra):
    return client.post(
        f"{BASE}/applications/{application.pk}/tags", {"name": name}, format="json", **extra
    )


def test_adding_a_switched_off_tag_is_refused_with_a_clear_message(w, api):
    TagFactory(company=w.company, name="Closed", status="inactive")
    body = assert_problem(add(api(w.rec), w.a1, "closed"), 400, "TAG_SWITCHED_OFF")
    assert body["fieldErrors"]["name"] == ["This tag is switched off."]
    assert Tag.objects.filter(company=w.company).count() == 1  # no second tag was made
    assert not ApplicationTag.objects.filter(application=w.a1).exists()


def test_adding_a_merged_tags_name_uses_its_target(w, api):
    target = TagFactory(company=w.company, name="Sharp")
    TagFactory(company=w.company, name="Keen", status="inactive", merged_into=target)
    resp = add(api(w.rec), w.a1, "KEEN")
    assert resp.status_code == 201, resp.content
    assert [t["name"] for t in resp.json()["tags"]] == ["Sharp"]
    assert Tag.objects.filter(company=w.company).count() == 2
    assert target.application_tags.count() == 1


def test_a_merged_tag_whose_target_was_switched_off_is_refused(w, api):
    target = TagFactory(company=w.company, name="Sharp", status="inactive")
    TagFactory(company=w.company, name="Keen", status="inactive", merged_into=target)
    assert_problem(add(api(w.rec), w.a1, "keen"), 400, "TAG_SWITCHED_OFF")


def test_links_to_switched_off_tags_still_show_and_can_be_removed(w, api, hr_admin):
    client = api(w.rec)
    tag_id = add(client, w.a1, "temp").json()["tags"][0]["id"]
    off = Tag.objects.get(pk=tag_id)
    assert post(api(w.hr), off, "deactivate", {"reason": "Not used"}).status_code == 200
    detail = client.get(f"{BASE}/applications/{w.a1.pk}").json()
    assert detail["tags"] == [{"id": tag_id, "name": "temp", "active": False}]
    removed = client.delete(f"{BASE}/applications/{w.a1.pk}/tags/{tag_id}")
    assert removed.status_code == 200 and removed.json()["tags"] == []


def test_tag_payload_marks_active_ones(w, api):
    client = api(w.rec)
    resp = add(client, w.a1, "live")
    assert resp.json()["tags"] == [
        {"id": str(Tag.objects.get(name="live").pk), "name": "live", "active": True}
    ]


def test_suggestions_list_active_tags_only(w, api):
    keep = TagFactory(company=w.company, name="Keep")
    TagFactory(company=w.company, name="Off", status="inactive")
    TagFactory(company=w.company, name="Merged", status="inactive", merged_into=keep)
    names = [t["name"] for t in api(w.rec).get(f"{BASE}/tags").json()["results"]]
    assert names == ["Keep"]
    assert api(w.rec).get(f"{BASE}/tags?search=off").json()["results"] == []


def test_bulk_tag_with_a_switched_off_name_fails_up_front(w, api):
    TagFactory(company=w.company, name="Closed", status="inactive")
    resp = api(w.rec).post(
        f"{BASE}/applications/bulk/tag",
        {"ids": [str(w.a1.pk), str(w.a2.pk)], "name": "CLOSED"},
        format="json",
    )
    assert_problem(resp, 400, "TAG_SWITCHED_OFF")
    assert not ApplicationTag.objects.exists()


def test_the_unique_name_is_case_insensitive_through_the_add_path(w, api):
    client = api(w.rec)
    add(client, w.a1, "Strong Fit")
    add(client, w.a2, "STRONG FIT")
    assert Tag.objects.filter(company=w.company).count() == 1


def test_tag_filter_still_finds_applications_after_a_merge(w, api):
    source = TagFactory(company=w.company, name="A")
    target = TagFactory(company=w.company, name="B")
    ApplicationTagFactory(application=w.a1, tag=source)
    assert post(api(w.hr), source, "merge", {"targetId": str(target.pk)}).status_code == 200
    rows = api(w.hr).get(f"{BASE}/applications?tags={target.pk}").json()["results"]
    assert [r["id"] for r in rows] == [str(w.a1.pk)]


# --- review fixes (U56 C4) ---------------------------------------------------------------------


def test_merge_writes_a_history_line_on_every_affected_application(w, api):
    source = TagFactory(company=w.company, name="Keen")
    target = TagFactory(company=w.company, name="Sharp")
    ApplicationTagFactory(application=w.a1, tag=source)
    ApplicationTagFactory(application=w.a2, tag=source)
    ApplicationTagFactory(application=w.a2, tag=target)  # doubles: dropped, still explained
    assert post(api(w.hr), source, "merge", {"targetId": str(target.pk)}).status_code == 200
    for application in (w.a1, w.a2):
        items = api(w.hr).get(f"{BASE}/history/application/{application.pk}").json()["results"]
        assert "The tag Keen was merged into Sharp" in [i["summary"] for i in items]


def test_tag_list_for_the_filter_includes_switched_off_tags_but_not_merged_ones(w, api):
    keep = TagFactory(company=w.company, name="Keep")
    TagFactory(company=w.company, name="Off", status="inactive")
    TagFactory(company=w.company, name="Merged", status="inactive", merged_into=keep)
    client = api(w.rec)
    default = client.get(f"{BASE}/tags").json()["results"]
    assert [t["name"] for t in default] == ["Keep"]
    everything = client.get(f"{BASE}/tags?include=switched-off").json()["results"]
    assert [(t["label"], t["active"]) for t in everything] == [
        ("Keep", True),
        ("Off (switched off)", False),
    ]
    assert client.get(f"{BASE}/tags?include=switched-off&search=off").json()["results"]
    assert api(w.panel_user).get(f"{BASE}/tags?include=switched-off").status_code == 200


def test_a_name_the_constraint_sees_as_equal_but_iexact_misses_is_a_400_not_a_500(
    w, api, monkeypatch
):
    from apps.applications.services import notes

    TagFactory(company=w.company, name="Keen")
    # The lookup finds nothing (as ``iexact`` can for a letter pair like sharp s), the insert hits
    # the lower(name) constraint, and the fallback finds nothing either.
    monkeypatch.setattr(notes, "find_tags_named", lambda *_a, **_k: Tag.objects.none())
    body = assert_problem(add(api(w.rec), w.a1, "keen"), 400, "TAG_NAME_TAKEN")
    assert body["fieldErrors"]["name"]


def test_sharp_s_pair_never_ends_in_a_server_error(w, api):
    client = api(w.rec)
    assert add(client, w.a1, "stra\u00dfe").status_code == 201
    second = add(client, w.a2, "STRA\u1e9eE")
    assert second.status_code in (201, 400), second.content
    if second.status_code == 400:
        assert second.json()["code"] == "TAG_NAME_TAKEN"


class _PausingLinks:
    """Stands in for ``notes.ApplicationTag``: pauses the adder just before it inserts the link,
    while it still holds whatever tag lock it took."""

    def __init__(self, pause):
        from apps.applications.models import ApplicationTag as real_model

        real = real_model.objects

        class _Objects:
            def get_or_create(_self, **kwargs):
                pause()
                return real.get_or_create(**kwargs)

            def __getattr__(_self, name):
                return getattr(real, name)

        self.objects = _Objects()

    def __getattr__(self, name):
        return getattr(ApplicationTag, name)


def _in_thread(fn):
    from django.db import connection

    try:
        return fn()
    finally:
        connection.close()


@pytest.mark.django_db(transaction=True)
def test_add_tag_never_deadlocks_with_two_merges_in_a_row(w, api, monkeypatch):
    """The real interleaving. (1) The adder reads tag A while A is active. (2) A is merged into B
    and that commits. (3) The adder locks A and is about to link B. (4) B is merged into C: that
    merge locks B and C and then needs A, which the adder holds. (5) The adder's foreign-key check
    needs B at commit. Locking A and then B against a merge that holds B and waits for A is a
    cycle ("deadlock detected", a 500). Now the adder sees A merged after it locks, gives up that
    attempt (releasing the lock), resolves B, and the merge simply waits for it."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from apps.applications.services import notes

    a = TagFactory(company=w.company, name="A")
    b = TagFactory(company=w.company, name="B")
    c = TagFactory(company=w.company, name="C")
    at_link, release = threading.Event(), threading.Event()
    real_usable = notes._usable
    first_read = {"pending": True}
    hr, rec = api(w.hr), api(w.rec)

    def usable(tag):
        if first_read["pending"] and str(tag.pk) == str(a.pk):
            first_read["pending"] = False  # between the read and the lock: A -> B commits
            with ThreadPoolExecutor(max_workers=1) as one:
                merged_first = one.submit(
                    _in_thread, lambda: post(hr, a, "merge", {"targetId": str(b.pk)})
                )
                assert merged_first.result(timeout=30).status_code == 200
        return real_usable(tag)

    def pause():
        at_link.set()
        release.wait(20)

    monkeypatch.setattr(notes, "_usable", usable)
    monkeypatch.setattr(notes, "ApplicationTag", _PausingLinks(pause))
    with ThreadPoolExecutor(max_workers=2) as pool:
        added = pool.submit(_in_thread, lambda: add(rec, w.a1, "A"))
        assert at_link.wait(30), "the adder never reached the link insert"
        merged = pool.submit(_in_thread, lambda: post(hr, b, "merge", {"targetId": str(c.pk)}))
        threading.Event().wait(1.5)  # long enough for the second merge to be waiting
        release.set()
        added_resp, merged_resp = added.result(timeout=60), merged.result(timeout=60)
    assert added_resp.status_code == 201, added_resp.content
    assert merged_resp.status_code == 200, merged_resp.content
    linked = ApplicationTag.objects.filter(application=w.a1).values_list("tag_id", flat=True)
    assert list(linked) == [c.pk]


@pytest.mark.django_db(transaction=True)
def test_add_tag_while_the_merge_of_its_target_waits_still_links_once(w, api, monkeypatch):
    """A is already merged into B; the adder holds B (FOR SHARE) while B is merged into C."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    a = TagFactory(company=w.company, name="A")
    b = TagFactory(company=w.company, name="B")
    c = TagFactory(company=w.company, name="C")
    Tag.objects.filter(pk=a.pk).update(status="inactive", merged_into=b)
    at_link, release = threading.Event(), threading.Event()

    def pause():
        at_link.set()
        release.wait(20)

    from apps.applications.services import notes

    monkeypatch.setattr(notes, "ApplicationTag", _PausingLinks(pause))
    hr, rec = api(w.hr), api(w.rec)
    with ThreadPoolExecutor(max_workers=2) as pool:
        added = pool.submit(_in_thread, lambda: add(rec, w.a1, "A"))
        assert at_link.wait(30)
        merged = pool.submit(_in_thread, lambda: post(hr, b, "merge", {"targetId": str(c.pk)}))
        threading.Event().wait(1.5)
        release.set()
        added_resp, merged_resp = added.result(timeout=60), merged.result(timeout=60)
    assert (added_resp.status_code, merged_resp.status_code) == (201, 200)
    linked = ApplicationTag.objects.filter(application=w.a1).values_list("tag_id", flat=True)
    assert list(linked) == [c.pk]


def test_merge_locks_again_when_a_tag_was_merged_into_the_source_while_it_waited(
    company, hr_admin, api, monkeypatch
):
    """The lock statement works from its own snapshot, so a tag merged into the source in the
    meantime is missed by the first pass; the merge looks again and repoints it too."""
    from apps.applications.services import tags as tag_service

    source = TagFactory(company=company, name="S")
    target = TagFactory(company=company, name="C")
    late = TagFactory(company=company, name="X")
    real = tag_service._lock_set
    calls = {"n": 0}

    def first_pass_misses_the_late_merge(*args):
        result = real(*args)
        calls["n"] += 1
        if calls["n"] == 1:  # X -> S commits after the first statement took its snapshot
            Tag.objects.filter(pk=late.pk).update(status="inactive", merged_into=source)
        return result

    monkeypatch.setattr(tag_service, "_lock_set", first_pass_misses_the_late_merge)
    assert post(api(hr_admin), source, "merge", {"targetId": str(target.pk)}).status_code == 200
    late.refresh_from_db()
    assert late.merged_into_id == target.pk  # no chain left behind
    assert calls["n"] >= 3


def test_adding_the_name_of_a_tag_merged_while_we_waited_follows_it_to_the_new_target(w, api):
    a = TagFactory(company=w.company, name="A")
    b = TagFactory(company=w.company, name="B")
    c = TagFactory(company=w.company, name="C")
    client = api(w.hr)
    post(client, a, "merge", {"targetId": str(b.pk)})
    post(client, b, "merge", {"targetId": str(c.pk)})
    resp = add(api(w.rec), w.a1, "a")
    assert resp.status_code == 201 and [t["name"] for t in resp.json()["tags"]] == ["C"]
