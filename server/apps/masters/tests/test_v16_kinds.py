"""V1.6 masters foundation (U44): extra fields, the five new kinds, Location.address.

The parametrised matrix in ``test_api.py`` already covers permissions, create/list, edit,
deactivate, export and isolation for every kind in ``KINDS``. This file covers what is new.
"""

import io

import pytest
from django.db import IntegrityError, transaction
from openpyxl import load_workbook

from apps.masters import selectors, services
from apps.masters.kinds import KINDS
from apps.masters.models import (
    AnswerList,
    Location,
    Qualification,
    ReasonOption,
    Signatory,
    Skill,
)
from core.models import Event
from core.testing.asserts import assert_event, assert_problem

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc/masters"


@pytest.fixture
def ctx(company, hr_admin, ctx_for):
    return ctx_for(hr_admin, company)


def post(api, user, kind, data):
    return api(user).post(f"{BASE}/{kind}", data, format="json")


# --- the four existing kinds keep their payloads -----------------------------------------------

OLD_KEYS = {
    "id", "status", "deactivatedAt", "deactivationReason", "createdAt", "updatedAt",
}  # fmt: skip


@pytest.mark.parametrize(
    ("kind", "data", "extra_keys"),
    [
        ("departments", {"name": "Audit", "code": "AUD"}, {"name", "code"}),
        ("locations", {"name": "Delhi", "code": "DEL"}, {"name", "code", "address"}),
        ("employment-types", {"name": "Full-time"}, {"name"}),
        ("rejection-reasons", {"label": "Not a fit"}, {"label"}),
    ],
)
def test_existing_kinds_payload_shape_is_unchanged(api, hr_admin, ctx, kind, data, extra_keys):
    """Only locations gain a field (address); nothing is removed or renamed."""
    created = post(api, hr_admin, kind, data).json()
    assert set(created) == OLD_KEYS | extra_keys
    listed = api(hr_admin).get(f"{BASE}/{kind}").json()["results"][0]
    assert set(listed) == set(created)
    event = Event.objects.get(event_type=KINDS[kind].event("created"))
    assert set(event.payload["after"]) == {"status"} | extra_keys - {"id"}


def test_existing_kind_export_columns_unchanged(api, hr_admin, ctx):
    for kind, expected in (
        ("employment-types", ["Name", "Status"]),
        ("rejection-reasons", ["Reason", "Status"]),
        ("departments", ["Name", "Code", "Status"]),
    ):
        resp = api(hr_admin).get(f"{BASE}/{kind}/export")
        header = [c.value for c in load_workbook(io.BytesIO(resp.content)).active[1]]
        assert header[: len(expected)] == expected


# --- Location.address ----------------------------------------------------------------------------


def test_location_address_create_edit_and_event(api, hr_admin, ctx):
    created = post(
        api, hr_admin, "locations", {"name": "Delhi", "address": "  12  Connaught\nPlace "}
    ).json()
    assert created["address"] == "12 Connaught Place"
    url = f"{BASE}/locations/{created['id']}"
    ok = api(hr_admin).patch(url, {"address": "5 Ring Road"}, format="json")
    assert ok.json()["address"] == "5 Ring Road"
    event = Event.objects.get(event_type="masters.location.updated")
    assert event.payload == {
        "before": {"address": "12 Connaught Place"},
        "after": {"address": "5 Ring Road"},
    }
    # an edit that does not send the address leaves it alone
    assert api(hr_admin).patch(url, {"name": "New Delhi"}, format="json").json()["address"]
    cleared = api(hr_admin).patch(url, {"address": ""}, format="json")
    assert cleared.json()["address"] == ""


def test_location_address_length_cap(api, hr_admin, ctx):
    resp = post(api, hr_admin, "locations", {"name": "Delhi", "address": "x" * 301})
    assert "address" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    assert (
        post(api, hr_admin, "locations", {"name": "Delhi", "address": "x" * 300}).status_code == 201
    )


def test_other_kinds_ignore_unknown_and_privileged_fields(api, hr_admin, other_company, ctx):
    """Mass assignment: status, company and ids in the body are not read."""
    resp = post(
        api,
        hr_admin,
        "skills",
        {"name": "Excel", "status": "inactive", "company": str(other_company.pk), "id": "x"},
    )
    assert resp.status_code == 201
    row = Skill.objects.get()
    assert row.status == "active" and row.company_id == ctx.company.pk
    assert post(api, hr_admin, "skills", {"name": "Tally", "address": "x"}).status_code == 201


# --- skills / qualifications / signatories --------------------------------------------------------


def test_skill_name_cap_is_the_job_cap(api, hr_admin, ctx):
    assert post(api, hr_admin, "skills", {"name": "s" * 60}).status_code == 201
    resp = post(api, hr_admin, "skills", {"name": "s" * 61})
    assert "name" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]


@pytest.mark.parametrize("kind", ["skills", "qualifications", "answer-lists", "signatories"])
def test_new_kinds_unique_ignoring_case_per_company(kind, api, hr_admin, other_company, ctx):
    data = {"name": "Same", **({"title": "Dir"} if kind == "signatories" else {})}
    assert post(api, hr_admin, kind, data).status_code == 201
    resp = post(api, hr_admin, kind, {**data, "name": "SAME"})
    assert "name" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    model = KINDS[kind].model
    # the same name is fine in another company
    model.objects.create(
        company=other_company, name="Same", **({"title": "x"} if kind == "signatories" else {})
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.create(
            company=ctx.company, name="sAmE", **({"title": "x"} if kind == "signatories" else {})
        )


def test_signatory_title_required_and_capped(api, hr_admin, ctx):
    resp = post(api, hr_admin, "signatories", {"name": "Anita Rao"})
    assert "title" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    resp = post(api, hr_admin, "signatories", {"name": "Anita Rao", "title": "t" * 121})
    assert "title" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    ok = post(api, hr_admin, "signatories", {"name": "Anita Rao", "title": "Director, HR"})
    assert ok.status_code == 201 and ok.json()["title"] == "Director, HR"
    edited = api(hr_admin).patch(
        f"{BASE}/signatories/{ok.json()['id']}", {"title": "CHRO"}, format="json"
    )
    assert edited.json()["title"] == "CHRO" and edited.json()["name"] == "Anita Rao"
    assert Signatory.objects.get().title == "CHRO"


def test_qualification_and_answer_list_payloads(api, hr_admin, ctx):
    assert post(api, hr_admin, "qualifications", {"name": "B.Com"}).json()["name"] == "B.Com"
    row = post(
        api, hr_admin, "answer-lists", {"name": "Notice period", "description": "Days"}
    ).json()
    assert row["description"] == "Days" and row["itemCount"] == 0
    assert Qualification.objects.count() == 1 and AnswerList.objects.count() == 1
    too_long = post(api, hr_admin, "answer-lists", {"name": "X", "description": "d" * 301})
    assert "description" in assert_problem(too_long, 400, "VALIDATION_ERROR")["fieldErrors"]


# --- reason lists ---------------------------------------------------------------------------------


def test_reason_category_is_required_and_checked(api, hr_admin, ctx):
    resp = post(api, hr_admin, "reasons", {"label": "Found another job"})
    assert "category" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    resp = post(api, hr_admin, "reasons", {"label": "X", "category": "nonsense"})
    assert "category" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    ok = post(api, hr_admin, "reasons", {"label": "Found another job", "category": "offer_decline"})
    assert ok.status_code == 201
    assert ok.json()["category"] == "offer_decline" and ok.json()["position"] == 0


def test_reason_label_unique_per_category_ignoring_case(api, hr_admin, ctx):
    one = {"label": "Other", "category": "offer_decline"}
    assert post(api, hr_admin, "reasons", one).status_code == 201
    resp = post(api, hr_admin, "reasons", {**one, "label": "OTHER"})
    assert "label" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    # the same label in another category is a different row
    other = post(api, hr_admin, "reasons", {**one, "category": "offer_withdraw"})
    assert other.status_code == 201
    # moving it into the first category would clash
    moved = api(hr_admin).patch(
        f"{BASE}/reasons/{other.json()['id']}", {"category": "offer_decline"}, format="json"
    )
    assert "label" in assert_problem(moved, 400, "VALIDATION_ERROR")["fieldErrors"]
    assert ReasonOption.objects.filter(category="offer_withdraw").count() == 1


def test_reason_category_change_onto_an_existing_label_is_refused(api, hr_admin, ctx):
    ReasonOption.objects.create(company=ctx.company, category="offer_decline", label="Other")
    mine = ReasonOption.objects.create(
        company=ctx.company, category="offer_withdraw", label="other"
    )
    resp = api(hr_admin).patch(
        f"{BASE}/reasons/{mine.pk}", {"category": "offer_decline"}, format="json"
    )
    assert "label" in assert_problem(resp, 400, "VALIDATION_ERROR")["fieldErrors"]
    mine.refresh_from_db()
    assert mine.category == "offer_withdraw"
    assert_event("masters.reason.updated", count=0)
    # a free target category works and writes one event
    ok = api(hr_admin).patch(
        f"{BASE}/reasons/{mine.pk}", {"category": "offer_revise"}, format="json"
    )
    assert ok.status_code == 200 and ok.json()["category"] == "offer_revise"
    assert_event("masters.reason.updated", count=1)


def test_candidate_reason_categories_match_the_client_flags():
    """One list of what candidates may see: the server constant and the client's `public` flags."""
    import re
    from pathlib import Path

    from apps.masters.models import CANDIDATE_REASON_CATEGORIES, REASON_CATEGORIES

    assert set(CANDIDATE_REASON_CATEGORIES) <= {value for value, _ in REASON_CATEGORIES}
    client = Path(__file__).resolve().parents[4] / "client/src/api/hooks/masterLists.ts"
    text = client.read_text(encoding="utf-8")
    flags = re.findall(r'value:\s*"(\w+)",\s*label:\s*"[^"]*",\s*public:\s*(true|false)', text)
    assert [v for v, _ in flags] == [v for v, _ in REASON_CATEGORIES]
    assert tuple(v for v, public in flags if public == "true") == CANDIDATE_REASON_CATEGORIES


def test_reason_database_constraints(ctx):
    ReasonOption.objects.create(company=ctx.company, category="offer_decline", label="Same")
    with pytest.raises(IntegrityError), transaction.atomic():
        ReasonOption.objects.create(company=ctx.company, category="offer_decline", label="SAME")
    with pytest.raises(IntegrityError), transaction.atomic():
        ReasonOption.objects.create(company=ctx.company, category="bogus", label="Other")
    ReasonOption.objects.create(company=ctx.company, category="offer_withdraw", label="Same")


def test_reason_position_validation_and_order(api, hr_admin, ctx):
    for label, cat, pos in (
        ("B", "offer_withdraw", 2),
        ("A", "offer_withdraw", 2),
        ("C", "offer_withdraw", 1),
        ("Z", "offer_decline", 9),
    ):
        post(api, hr_admin, "reasons", {"label": label, "category": cat, "position": pos})
    got = [r["label"] for r in api(hr_admin).get(f"{BASE}/reasons").json()["results"]]
    assert got == ["Z", "C", "A", "B"]  # category, position, label
    bad = post(
        api, hr_admin, "reasons", {"label": "Q", "category": "offer_decline", "position": "x"}
    )
    assert "position" in assert_problem(bad, 400, "VALIDATION_ERROR")["fieldErrors"]
    big = post(
        api, hr_admin, "reasons", {"label": "Q", "category": "offer_decline", "position": 10000}
    )
    assert "position" in assert_problem(big, 400, "VALIDATION_ERROR")["fieldErrors"]
    neg = post(
        api, hr_admin, "reasons", {"label": "Q", "category": "offer_decline", "position": -1}
    )
    assert "position" in assert_problem(neg, 400, "VALIDATION_ERROR")["fieldErrors"]
    flag = post(
        api, hr_admin, "reasons", {"label": "Q", "category": "offer_decline", "position": True}
    )
    assert flag.status_code == 400


def test_reason_category_filter_and_options_listing(api, hr_admin, recruiter, other_company, ctx):
    ReasonOption.objects.create(company=other_company, category="offer_decline", label="Foreign")
    for label, cat in (("A", "offer_decline"), ("B", "offer_withdraw"), ("C", "offer_decline")):
        ReasonOption.objects.create(company=ctx.company, category=cat, label=label)
    ReasonOption.objects.filter(label="C").update(status="inactive")

    def labels(qs, who=recruiter):
        return [r["label"] for r in api(who).get(f"{BASE}/reasons{qs}").json()["results"]]

    assert labels("?category=offer_decline&status=active") == ["A"]
    assert labels("?category=offer_decline") == ["A", "C"]
    assert labels("?category=offer_decline,offer_withdraw") == ["A", "C", "B"]
    assert labels("?search=b") == ["B"]
    assert_problem(api(hr_admin).get(f"{BASE}/reasons?category=nope"), 400, "VALIDATION_ERROR")
    assert "Foreign" not in labels("?pageSize=250")


def test_reason_event_and_deactivate(api, hr_admin, ctx):
    row = post(api, hr_admin, "reasons", {"label": "Other", "category": "interview_cancel"}).json()
    event = Event.objects.get(event_type="masters.reason.created")
    assert event.payload["after"]["category"] == "interview_cancel"
    resp = api(hr_admin).post(
        f"{BASE}/reasons/{row['id']}/deactivate", {"reason": "Not used"}, format="json"
    )
    assert resp.json()["status"] == "inactive"
    assert_event("masters.reason.deactivated")


# --- export ---------------------------------------------------------------------------------------


def test_export_has_extra_columns_with_readable_values(api, hr_admin, ctx):
    Location.objects.create(company=ctx.company, name="Delhi", address="12 CP")
    ReasonOption.objects.create(
        company=ctx.company, category="offer_decline", label="Other", position=3
    )
    loc = load_workbook(io.BytesIO(api(hr_admin).get(f"{BASE}/locations/export").content)).active
    assert [c.value for c in loc[1]][:4] == ["Name", "Code", "Address", "Status"]
    assert [c.value for c in loc[2]][:3] == ["Delhi", None, "12 CP"] or loc[2][2].value == "12 CP"
    sheet = load_workbook(io.BytesIO(api(hr_admin).get(f"{BASE}/reasons/export").content)).active
    header = [c.value for c in sheet[1]]
    assert header[:4] == ["Reason", "Category", "Position", "Status"]
    assert [c.value for c in sheet[2]][:3] == ["Other", "Offer declined by candidate", 3]
    lists = load_workbook(
        io.BytesIO(api(hr_admin).get(f"{BASE}/answer-lists/export?format=xlsx").content)
    ).active
    assert [c.value for c in lists[1]][:3] == ["Name", "Description", "Items"]


# --- import ----------------------------------------------------------------------------------------


def run_import(client, entity, rows):
    imp = "/api/v1/c/vdtc/imports"
    batch = client.post(
        f"{imp}/{entity}/validate", {"filename": f"{entity}.xlsx", "rows": rows}, format="json"
    ).json()
    keep = [r["index"] for r in batch["rows"] if r["status"] != "invalid"]
    done = client.post(
        f"{imp}/{entity}/commit", {"batchId": batch["batchId"], "rowIndexes": keep}, format="json"
    ).json()
    return batch, done


def test_import_reasons_by_category_label_or_value(api, hr_admin, ctx):
    rows = [
        {"label": "Found another job", "category": "Offer declined by candidate", "position": 1},
        {"label": "Found another job", "category": "offer_withdraw"},  # other category: new row
        {"label": "FOUND ANOTHER JOB", "category": "offer_decline"},  # same file: duplicate
        {"label": "Bad category", "category": "nonsense"},
    ]
    batch, done = run_import(api(hr_admin), "reasons", rows)
    assert [r["status"] for r in batch["rows"]] == ["valid", "valid", "duplicate", "invalid"]
    assert done["created"] == 2
    assert set(ReasonOption.objects.values_list("category", flat=True)) == {
        "offer_decline",
        "offer_withdraw",
    }
    _, again = run_import(api(hr_admin), "reasons", rows[:2])
    assert again["created"] == 0 and ReasonOption.objects.count() == 2


def test_import_skills_signatories_locations_with_address(api, hr_admin, ctx):
    _, done = run_import(api(hr_admin), "skills", [{"name": "MS Excel"}, {"name": "ms excel"}])
    assert done["created"] == 1
    batch, done = run_import(
        api(hr_admin),
        "signatories",
        [{"name": "Anita Rao", "title": "Director"}, {"name": "No Title"}],
    )
    assert [r["status"] for r in batch["rows"]] == ["valid", "invalid"]
    assert Signatory.objects.get().title == "Director"
    run_import(api(hr_admin), "locations", [{"name": "Delhi", "address": "12 CP"}])
    assert Location.objects.get().address == "12 CP"


# --- service-level --------------------------------------------------------------------------------


def test_clean_values_partial_skips_unsent_extras():
    values = services.clean_values(KINDS["reasons"], {"position": "5"}, partial=True)
    assert values == {"position": 5}
    with pytest.raises(services.ValidationFailed):
        services.clean_values(KINDS["reasons"], {"label": "x"})  # category missing


def test_active_listing_is_company_scoped(ctx, other_company):
    Skill.objects.create(company=other_company, name="Foreign")
    Skill.objects.create(company=ctx.company, name="Mine")
    names = [s.name for s in selectors.scoped(KINDS["skills"], ctx.company)]
    assert names == ["Mine"]
