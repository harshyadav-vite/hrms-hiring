import datetime as dt
import decimal
import uuid

import pytest
from django.http import QueryDict

from core.errors import ValidationFailed
from core.filters import (
    BoolFilter,
    DateRangeFilter,
    EnumFilter,
    FilterSpec,
    NumberRangeFilter,
    RelationFilter,
    TextFilter,
    apply_filters,
)
from core.pagination import paginate
from core.tests.models import Widget

SPEC = FilterSpec(
    fields={
        "category": EnumFilter("category"),
        "name": TextFilter("name"),
        "flagged": BoolFilter("is_flagged"),
        "parent": RelationFilter("parent"),
        "qty": NumberRangeFilter("qty"),
        "due": DateRangeFilter("due_at"),
        "born": DateRangeFilter("born_on"),
    },
    search=["name", "notes"],
    sort={"name": "name", "qty": "qty", "due": "due_at", "created": "created_at"},
    default_sort="-created_at",
)


def qd(**params):
    q = QueryDict(mutable=True)
    for key, value in params.items():
        q[key] = value
    return q


@pytest.fixture
def company(db):
    from apps.companies.models import Company

    return Company.objects.create(name="Acme", slug="acme", code="ACME")


def make(company, name, **kw):
    return Widget.objects.create(company=company, name=name, **kw)


@pytest.fixture
def widgets(company):
    parent = make(company, "Parent")
    return {
        "a": make(company, "Alpha bolt", category="x", qty=1, notes="shiny", is_flagged=True),
        "b": make(company, "Beta nut", category="y", qty=5, parent=parent),
        "c": make(company, "Gamma bolt", category="x", qty=10, notes="rusty"),
        "parent": parent,
    }


def names(qs):
    return [w.name for w in qs]


def run(params, qs=None):
    return apply_filters(qs if qs is not None else Widget.objects.all(), params, SPEC)


def test_enum_filter_single_and_multiple(widgets):
    assert set(names(run(qd(category="x")))) == {"Alpha bolt", "Gamma bolt"}
    assert set(names(run(qd(category="x,y")))) == {"Alpha bolt", "Gamma bolt", "Beta nut"}


def test_enum_filter_with_choices_rejects_unknown():
    spec = FilterSpec(fields={"category": EnumFilter("category", choices=("x", "y"))})
    with pytest.raises(ValidationFailed) as caught:
        apply_filters(Widget.objects.all(), qd(category="z"), spec)
    assert caught.value.code == "VALIDATION_ERROR" and "category" in caught.value.field_errors


def test_text_filter_is_case_insensitive_contains(widgets):
    assert names(run(qd(name="BETA"))) == ["Beta nut"]


def test_bool_filter(widgets):
    assert names(run(qd(flagged="true"))) == ["Alpha bolt"]
    assert "Alpha bolt" not in names(run(qd(flagged="false")))
    with pytest.raises(ValidationFailed):
        run(qd(flagged="maybe"))


def test_relation_filter(widgets):
    assert names(run(qd(parent=str(widgets["parent"].id)))) == ["Beta nut"]
    with pytest.raises(ValidationFailed) as caught:
        run(qd(parent="not-a-uuid"))
    assert "parent" in caught.value.field_errors
    assert run(qd(parent=f"{uuid.uuid4()},{widgets['parent'].id}")).count() == 1


def test_number_range_filter(widgets):
    assert set(names(run(qd(qty_min="5")))) == {"Beta nut", "Gamma bolt"}
    assert names(run(qd(qty_min="2", qty_max="9"))) == ["Beta nut"]
    with pytest.raises(ValidationFailed) as caught:
        run(qd(qty_max="abc"))
    assert "qty_max" in caught.value.field_errors


def test_search_matches_any_configured_path(widgets):
    assert names(run(qd(search="rusty"))) == ["Gamma bolt"]
    assert set(names(run(qd(search="bolt")))) == {"Alpha bolt", "Gamma bolt"}
    assert names(run(qd(search="bolt shiny"))) == ["Alpha bolt"]  # every word must match somewhere
    assert run(qd(search="   ")).count() == 4


def test_date_range_on_datetime_uses_ist_days(company):
    # 18:30 UTC on 29-11 is 00:00 IST on 30-11
    on_edge = make(company, "edge", due_at=dt.datetime(2026, 11, 29, 18, 30, tzinfo=dt.UTC))
    before = make(company, "before", due_at=dt.datetime(2026, 11, 29, 18, 29, tzinfo=dt.UTC))
    make(company, "end", due_at=dt.datetime(2026, 11, 30, 18, 29, tzinfo=dt.UTC))
    after = make(company, "after", due_at=dt.datetime(2026, 11, 30, 18, 30, tzinfo=dt.UTC))
    got = set(names(run(qd(due_from="2026-11-30", due_to="2026-11-30"))))
    assert got == {"edge", "end"}
    assert before.name not in got and after.name not in got and on_edge.name in got


def test_date_range_on_date_field_is_inclusive(company):
    make(company, "d1", born_on=dt.date(2026, 1, 1))
    make(company, "d2", born_on=dt.date(2026, 1, 31))
    make(company, "d3", born_on=dt.date(2026, 2, 1))
    assert set(names(run(qd(born_from="2026-01-01", born_to="2026-01-31")))) == {"d1", "d2"}
    with pytest.raises(ValidationFailed) as caught:
        run(qd(born_from="31-01-2026"))
    assert "born_from" in caught.value.field_errors


def test_unknown_params_are_ignored(widgets):
    assert run(qd(nonsense="1", other="2")).count() == 4


def test_sort_multi_and_validation(widgets):
    got = names(run(qd(sort="qty,-name"), Widget.objects.filter(category__in=["x", "y"])))
    assert got == ["Alpha bolt", "Beta nut", "Gamma bolt"]
    with pytest.raises(ValidationFailed) as caught:
        run(qd(sort="secret"))
    assert "sort" in caught.value.field_errors


def test_default_sort_is_newest_first(widgets):
    # Windows clocks tick coarsely: set timestamps explicitly, not by insert order
    base = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    for offset, key in enumerate(["parent", "a", "b", "c"]):
        Widget.objects.filter(pk=widgets[key].pk).update(
            created_at=base + dt.timedelta(days=offset)
        )
    assert names(run(qd()))[0] == "Gamma bolt"


# --- pagination ----------------------------------------------------------------------------------


def to_payload(w):
    return {"id": str(w.id), "name": w.name}


def walk(qs, **extra):
    """Follow nextCursor to the end; returns the list of pages (each a list of names)."""
    pages, cursor = [], None
    while True:
        params = qd(pageSize="25", **extra)
        if cursor:
            params["cursor"] = cursor
        page = paginate(qs, params, to_payload=to_payload)
        pages.append([r["name"] for r in page["results"]])
        cursor = page["nextCursor"]
        if not cursor:
            return pages, page


@pytest.fixture
def many(company):
    # 60 rows; qty has many equal values and some NULLs to stress the tiebreaker
    for i in range(60):
        make(company, f"w{i:02d}", qty=None if i % 7 == 0 else i % 4)
    return Widget.objects.all()


@pytest.mark.parametrize("sort", ["qty", "-qty", "name", "-name", "qty,-name", "-qty,name", ""])
def test_cursor_stability_with_equal_and_null_sort_keys(many, sort):
    qs = apply_filters(many, qd(sort=sort) if sort else qd(), SPEC)
    pages, last = walk(qs, **({"sort": sort} if sort else {}))
    flat = [n for p in pages for n in p]
    assert len(flat) == 60 and len(set(flat)) == 60  # nothing skipped, nothing repeated
    assert [len(p) for p in pages] == [25, 25, 10]
    assert last["count"] == 60
    assert flat == [w.name for w in qs.order_by(*qs.query.order_by, "pk")]


def test_prev_cursor_walks_back_to_identical_pages(many):
    qs = apply_filters(many, qd(sort="qty,-name"), SPEC)
    first = paginate(qs, qd(pageSize="25"), to_payload=to_payload)
    assert first["prevCursor"] is None and first["nextCursor"]
    second = paginate(qs, qd(pageSize="25", cursor=first["nextCursor"]), to_payload=to_payload)
    assert second["prevCursor"] and second["nextCursor"]
    third = paginate(qs, qd(pageSize="25", cursor=second["nextCursor"]), to_payload=to_payload)
    assert third["nextCursor"] is None and len(third["results"]) == 10
    back = paginate(qs, qd(pageSize="25", cursor=third["prevCursor"]), to_payload=to_payload)
    assert back["results"] == second["results"]
    back2 = paginate(qs, qd(pageSize="25", cursor=back["prevCursor"]), to_payload=to_payload)
    assert back2["results"] == first["results"]
    assert back2["prevCursor"] is None and back2["nextCursor"]


def test_page_size_whitelist_and_default(many):
    default = paginate(apply_filters(many, qd(), SPEC), qd(), to_payload=to_payload)
    assert len(default["results"]) == 50 and default["nextCursor"]
    for bad in ("10", "0", "abc", "-5", "1000"):
        with pytest.raises(ValidationFailed) as caught:
            paginate(many, qd(pageSize=bad), to_payload=to_payload)
        assert "pageSize" in caught.value.field_errors
    for ok in ("25", "50", "100", "250"):
        paginate(many, qd(pageSize=ok), to_payload=to_payload)


def test_bad_cursor_is_a_validation_error(many):
    for bad in ("garbage", "e30", "eyJkIjoieCIsInYiOltdfQ"):
        with pytest.raises(ValidationFailed) as caught:
            paginate(many, qd(cursor=bad), to_payload=to_payload)
        assert "cursor" in caught.value.field_errors


def test_empty_result_and_count(db, company):
    page = paginate(Widget.objects.none(), qd(), to_payload=to_payload)
    assert page == {"results": [], "nextCursor": None, "prevCursor": None, "count": 0}


def test_count_is_total_not_page(many):
    page = paginate(many.order_by("name"), qd(pageSize="25"), to_payload=to_payload)
    assert page["count"] == 60 and len(page["results"]) == 25


def test_pagination_over_datetime_and_decimal_keys(company):
    base = dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.UTC)
    for i in range(30):
        make(
            company,
            f"d{i:02d}",
            due_at=base + dt.timedelta(minutes=i % 3),
            price=decimal.Decimal(i % 2),
        )
    qs = apply_filters(Widget.objects.all(), qd(sort="due"), SPEC)
    pages, _ = walk(qs, sort="due")
    flat = [n for p in pages for n in p]
    assert flat == [w.name for w in qs.order_by(*qs.query.order_by, "pk")]
    assert len(set(flat)) == 30


def test_pagination_over_related_sort_path(company):
    parent = make(company, "P")
    for i in range(30):
        make(company, f"c{i:02d}", parent=parent if i % 2 else None)
    qs = Widget.objects.all().order_by("parent__name", "name")
    pages, _ = walk(qs)
    assert [n for p in pages for n in p] == [
        w.name for w in qs.order_by("parent__name", "name", "pk")
    ]
