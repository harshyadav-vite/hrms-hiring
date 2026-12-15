"""Per-app company initialisers (U41 C2): masters, stages, email templates, offer templates.

Each one is run twice (no duplicates), is checked against a copy source (as that company edited it)
and against a source the caller may not read.
"""

import pytest

from apps.companies.models import Company
from apps.companies.services.initialise import initialise_company
from apps.masters.company_init import copyable_columns
from apps.masters.kinds import KINDS
from apps.masters.models import (
    REASON_CATEGORIES,
    AnswerList,
    AnswerListItem,
    Department,
    EmploymentType,
    Location,
    ReasonOption,
    RejectionReason,
)
from apps.messaging.merge_fields import CANDIDATE_TYPES
from apps.messaging.models import EmailTemplate
from apps.messaging.services.templates import seed_templates
from apps.offers import services as offer_services
from apps.offers.models import OfferTemplate
from apps.stages.models import PipelineStage, StageTemplate, StageTemplateItem
from apps.stages.selectors import entries_of
from core import storage
from core.errors import ValidationFailed
from core.models import Event
from core.tenancy import build_context, system_context

pytestmark = pytest.mark.django_db

NONE_OF_THE_REST = {
    "masters": {"choices": []},
    "stages": {"mode": "none"},
    "email_templates": {"mode": "none"},
    "offer_templates": {"mode": "none"},
}


@pytest.fixture
def newco(db):
    return Company.objects.create(name="Newco", slug="newco", code="NEWCO")


def run(company, options, user=None):
    ctx = build_context(user, company) if user else system_context(company, source="system")
    return initialise_company(company, options={**NONE_OF_THE_REST, **options}, ctx=ctx)


# --- masters -------------------------------------------------------------------------------------


@pytest.fixture
def vdtc_masters(company):
    Department.objects.create(company=company, name="Audit", code="AUD")
    Department.objects.create(company=company, name="Tax", code="TAX")
    Department.objects.create(company=company, name="Old", code="OLD", status="inactive")
    Location.objects.create(company=company, name="Head office", code="HO")
    Location.objects.create(company=company, name="Pune", code="")
    RejectionReason.objects.create(company=company, label="Not a fit")
    EmploymentType.objects.create(company=company, name="Full-time")
    return company


def test_copy_takes_active_rows_only_with_their_codes(vdtc_masters, newco):
    result = run(
        newco,
        {
            "masters": {
                "choices": [
                    {"kind": "departments", "mode": "copy", "source": "vdtc"},
                    {"kind": "locations", "mode": "copy", "source": "vdtc"},
                ]
            }
        },
    )
    assert result["masters"]["departments"]["created"] == 2
    assert result["masters"]["locations"]["created"] == 2
    mine = Department.objects.filter(company=newco)
    assert {(d.name, d.code) for d in mine} == {("Audit", "AUD"), ("Tax", "TAX")}
    assert all(d.status == "active" for d in mine)
    assert {(x.name, x.code) for x in Location.objects.filter(company=newco)} == {
        ("Head office", "HO"),
        ("Pune", ""),
    }
    # The source is untouched and the new rows belong to the new company only.
    assert Department.objects.filter(company=vdtc_masters).count() == 3
    assert (
        not Department.objects.filter(company=newco, pk__in=mine.values("pk"))
        .exclude(company=newco)
        .exists()
    )


def test_masters_copy_runs_twice_without_duplicates(vdtc_masters, newco):
    options = {"masters": {"choices": [{"kind": "departments", "mode": "copy", "source": "vdtc"}]}}
    run(newco, options)
    again = run(newco, options)
    assert again["masters"]["departments"] == {
        "mode": "copy",
        "source": "vdtc",
        "created": 0,
        "skipped": 2,
    }
    assert Department.objects.filter(company=newco).count() == 2


def test_copy_skips_rows_that_would_clash_and_never_overwrites(vdtc_masters, newco):
    Location.objects.create(company=newco, name="HEAD OFFICE", code="X1")
    Department.objects.create(company=newco, name="Own audit", code="AUD")
    result = run(
        newco,
        {
            "masters": {
                "choices": [
                    {"kind": "locations", "mode": "copy", "source": "vdtc"},
                    {"kind": "departments", "mode": "copy", "source": "vdtc"},
                ]
            }
        },
    )
    assert result["masters"]["locations"]["created"] == 1  # Pune only
    assert result["masters"]["departments"]["created"] == 1  # Tax only (AUD code is taken)
    assert Department.objects.get(company=newco, code="AUD").name == "Own audit"


def test_standard_sets_and_empty(newco):
    result = run(
        newco,
        {
            "masters": {
                "choices": [
                    {"kind": "employment-types", "mode": "standard"},
                    {"kind": "rejection-reasons", "mode": "standard"},
                    {"kind": "departments", "mode": "empty"},
                ]
            }
        },
    )
    assert EmploymentType.objects.filter(company=newco).count() == 6
    assert (
        RejectionReason.objects.filter(company=newco).count()
        == result["masters"]["rejection-reasons"]["created"]
    )
    assert not Department.objects.filter(company=newco).exists()


@pytest.mark.parametrize(
    "choice, field",
    [
        ({"kind": "nonsense", "mode": "empty"}, "masters.0.kind"),
        ({"kind": "departments", "mode": "standard"}, "masters.0.mode"),
        ({"kind": "departments", "mode": "bogus"}, "masters.0.mode"),
        ({"kind": "departments", "mode": "copy"}, "masters.0.source"),
        ({"kind": "departments", "mode": "copy", "source": "no-such"}, "masters.0.source"),
    ],
)
def test_bad_master_choices_are_field_errors(newco, choice, field):
    with pytest.raises(ValidationFailed) as caught:
        run(newco, {"masters": {"choices": [choice]}})
    assert field in caught.value.field_errors


def test_a_kind_chosen_twice_is_refused(newco):
    twice = [{"kind": "departments", "mode": "empty"}] * 2
    with pytest.raises(ValidationFailed):
        run(newco, {"masters": {"choices": twice}})


def test_a_non_admin_cannot_copy_from_a_company_they_do_not_belong_to(
    vdtc_masters, newco, other_company, make_user
):
    """Tenant isolation: an unknown source and a source you may not read look the same."""
    hr = make_user(company=other_company, roles=["hr_admin"])
    from apps.accounts.models import CompanyMembership

    CompanyMembership.objects.create(user=hr, company=newco, roles=["hr_admin"])
    ctx = build_context(hr, newco)
    options = {"masters": {"choices": [{"kind": "departments", "mode": "copy", "source": "vdtc"}]}}
    with pytest.raises(ValidationFailed) as caught:
        initialise_company(newco, options={**NONE_OF_THE_REST, **options}, ctx=ctx)
    assert "masters.0.source" in caught.value.field_errors
    assert not Department.objects.filter(company=newco).exists()
    # ... but the same user may copy from a company they are a member of.
    options["masters"]["choices"][0]["source"] = "vite"
    initialise_company(newco, options={**NONE_OF_THE_REST, **options}, ctx=ctx)


def test_the_technical_admin_may_copy_from_any_company(vdtc_masters, newco, tech_admin):
    result = run(
        newco,
        {"masters": {"choices": [{"kind": "departments", "mode": "copy", "source": "vdtc"}]}},
        user=tech_admin,
    )
    assert result["masters"]["departments"]["created"] == 2


# --- stages --------------------------------------------------------------------------------------


@pytest.fixture
def vdtc_stages(company):
    phone = PipelineStage.objects.create(
        company=company, name="Phone screen", candidate_label="Being reviewed", position=1
    )
    case = PipelineStage.objects.create(company=company, name="Case study", position=2)
    off = PipelineStage.objects.create(company=company, name="Retired", position=3, active=False)
    template = StageTemplate.objects.create(company=company, name="Standard", is_default=True)
    # entries: applied, phone, screening, case, shortlisted, retired
    for position, stage in ((1, phone), (3, case), (5, off)):
        StageTemplateItem.objects.create(template=template, stage=stage, position=position)
    plain = StageTemplate.objects.create(company=company, name="Plain")
    return company, template, plain


def test_stages_copy_keeps_order_default_and_drops_inactive(vdtc_stages, newco):
    company, template, _ = vdtc_stages
    result = run(newco, {"stages": {"mode": "copy", "source": "vdtc"}})
    assert result["stages"]["stages_created"] == 2
    assert result["stages"]["templates_created"] == 2
    names = {s.name: s for s in PipelineStage.objects.filter(company=newco)}
    assert set(names) == {"Phone screen", "Case study"}
    assert names["Phone screen"].candidate_label == "Being reviewed"
    mine = StageTemplate.objects.get(company=newco, name="Standard")
    assert mine.is_default is True
    keys = entries_of(mine)
    assert keys[0] == "applied" and keys[2] == "screening" and keys[4] == "shortlisted"
    assert keys[1] == f"custom:{names['Phone screen'].pk}"
    assert keys[3] == f"custom:{names['Case study'].pk}"
    assert len(keys) == 5  # the retired stage did not come along
    # Nothing points back at the source company.
    assert (
        not StageTemplateItem.objects.filter(template__company=newco)
        .exclude(stage__company=newco)
        .exists()
    )
    assert StageTemplate.objects.get(company=company, name="Standard").items.count() == 3


def test_stages_copy_runs_twice_without_duplicates(vdtc_stages, newco):
    run(newco, {"stages": {"mode": "copy", "source": "vdtc"}})
    again = run(newco, {"stages": {"mode": "copy", "source": "vdtc"}})
    assert again["stages"]["stages_created"] == 0 and again["stages"]["templates_created"] == 0
    assert PipelineStage.objects.filter(company=newco).count() == 2
    assert StageTemplate.objects.filter(company=newco).count() == 2
    assert StageTemplate.objects.filter(company=newco, is_default=True).count() == 1


def test_stages_none_creates_nothing(vdtc_stages, newco):
    result = run(newco, {"stages": {"mode": "none"}})
    assert result["stages"] == {"mode": "none"}
    assert not PipelineStage.objects.filter(company=newco).exists()


def test_stages_copy_does_not_steal_an_existing_default(vdtc_stages, newco):
    StageTemplate.objects.create(company=newco, name="Mine", is_default=True)
    run(newco, {"stages": {"mode": "copy", "source": "vdtc"}})
    assert StageTemplate.objects.get(company=newco, is_default=True).name == "Mine"


# --- email templates -----------------------------------------------------------------------------


def test_email_templates_standard_runs_twice(newco):
    first = run(newco, {"email_templates": {"mode": "standard"}})
    assert first["email_templates"]["standard"] == len(CANDIDATE_TYPES) == 10
    again = run(newco, {"email_templates": {"mode": "standard"}})
    assert again["email_templates"]["standard"] == 0
    assert EmailTemplate.objects.filter(company=newco).count() == 10


def test_email_templates_copy_uses_the_wording_the_source_edited(company, newco):
    seed_templates(company)
    edited = EmailTemplate.objects.get(company=company, email_type=CANDIDATE_TYPES[0])
    edited.subject = "Edited at VDTC"
    edited.save()
    # An older, inactive version must not be copied.
    EmailTemplate.objects.filter(company=company, email_type=CANDIDATE_TYPES[1]).update(
        active=False
    )
    EmailTemplate.objects.create(
        company=company,
        email_type=CANDIDATE_TYPES[1],
        version=2,
        subject="v2",
        body_html="<p>v2</p>",
        active=True,
    )
    result = run(newco, {"email_templates": {"mode": "copy", "source": "vdtc"}})
    assert result["email_templates"]["copied"] == 10
    mine = EmailTemplate.objects.filter(company=newco)
    assert mine.count() == 10 and not mine.exclude(version=1).exists()
    assert mine.get(email_type=CANDIDATE_TYPES[0]).subject == "Edited at VDTC"
    assert mine.get(email_type=CANDIDATE_TYPES[1]).subject == "v2"
    again = run(newco, {"email_templates": {"mode": "copy", "source": "vdtc"}})
    assert again["email_templates"]["copied"] == 0
    assert EmailTemplate.objects.filter(company=newco).count() == 10


def test_email_templates_copy_from_a_bare_source_falls_back_to_standard(company, newco):
    result = run(newco, {"email_templates": {"mode": "copy", "source": "vdtc"}})
    assert result["email_templates"]["copied"] == 0
    assert result["email_templates"]["standard"] == 10


# --- offer templates -----------------------------------------------------------------------------


def test_offer_templates_standard_gives_the_draft_and_runs_twice(newco):
    first = run(newco, {"offer_templates": {"mode": "standard"}})
    assert first["offer_templates"]["standard"] == 1
    again = run(newco, {"offer_templates": {"mode": "standard"}})
    assert again["offer_templates"]["standard"] == 0
    rows = OfferTemplate.objects.filter(company=newco)
    assert rows.count() == 1 and rows.get().is_draft_seed


def test_offer_templates_copy_stores_the_file_again_for_the_new_company(company, newco):
    offer_services.seed_draft_template(company)
    source = OfferTemplate.objects.get(company=company)
    result = run(newco, {"offer_templates": {"mode": "copy", "source": "vdtc"}})
    assert result["offer_templates"]["copied"] == 1
    mine = OfferTemplate.objects.select_related("document").get(company=newco)
    assert (mine.name, mine.version, mine.is_draft_seed) == (source.name, 1, True)
    assert mine.document.company_id == newco.pk and mine.document.pk != source.document.pk
    assert storage.read_bytes(mine.document) == storage.read_bytes(source.document)
    again = run(newco, {"offer_templates": {"mode": "copy", "source": "vdtc"}})
    assert again["offer_templates"]["copied"] == 0
    assert OfferTemplate.objects.filter(company=newco).count() == 1


def test_offer_templates_copy_takes_only_the_latest_version(company, newco):
    offer_services.seed_draft_template(company)
    first = OfferTemplate.objects.get(company=company)
    data = storage.read_bytes(first.document)
    offer_services._store_template(
        company=company,
        name=first.name,
        data=data + b"",
        filename="v2.docx",
        actor=None,
        request=None,
        is_draft_seed=False,
    )
    run(newco, {"offer_templates": {"mode": "copy", "source": "vdtc"}})
    mine = OfferTemplate.objects.get(company=newco)
    assert mine.version == 1 and mine.is_draft_seed is False


def test_offer_templates_copy_from_a_bare_source_falls_back_to_the_draft(company, newco):
    result = run(newco, {"offer_templates": {"mode": "copy", "source": "vdtc"}})
    assert result["offer_templates"]["copied"] == 0 and result["offer_templates"]["standard"] == 1


# --- events --------------------------------------------------------------------------------------


def test_every_initialiser_leaves_an_event(vdtc_stages, newco):
    seed_templates(vdtc_stages[0])
    run(
        newco,
        {
            "masters": {"choices": [{"kind": "departments", "mode": "empty"}]},
            "stages": {"mode": "copy", "source": "vdtc"},
            "email_templates": {"mode": "standard"},
            "offer_templates": {"mode": "standard"},
        },
    )
    kinds = set(
        Event.objects.filter(company=newco, event_type__startswith="companies.init.").values_list(
            "event_type", flat=True
        )
    )
    assert kinds == {
        "companies.init.masters",
        "companies.init.stages",
        "companies.init.email_templates",
        "companies.init.offer_templates",
    }


# --- every master kind is copied, generically (C5) ----------------------------------------------------


def _values(kind, n: int, *, tag: str = "") -> dict:
    """Create values for a row of any kind, built from the kind's own description."""
    values = {kind.label_field: f"{tag}{kind.slug} {n}"[: kind.label_max]}
    if kind.has_code:
        values["code"] = f"K{n}{tag.upper()[:3]}".replace(" ", "")
    for extra in kind.extra_fields:
        if extra.type == "choice":
            values[extra.name] = extra.choices[n % len(extra.choices)][0]
        elif extra.type == "int":
            values[extra.name] = n
        else:
            values[extra.name] = f"{extra.name} {n}"[: extra.max_length]
    return values


def _fill(company, tag: str = "") -> dict:
    """Two active rows and one inactive row of every kind (items for kinds with children)."""
    made = {}
    for slug, kind in KINDS.items():
        rows = [
            kind.model.objects.create(company=company, **_values(kind, n, tag=tag)) for n in (1, 2)
        ]
        kind.model.objects.create(company=company, status="inactive", **_values(kind, 3, tag=tag))
        if kind.children is not None:
            child = kind.children
            for position, label in enumerate(("Zero", "One", "Two")):
                child.model.objects.create(
                    company=company, position=position, label=label, **{child.fk: rows[0]}
                )
        made[slug] = rows
    return made


ALL_COPY = {"masters": {"choices": [{"kind": s, "mode": "copy", "source": "vdtc"} for s in KINDS]}}


def _content(kind, row) -> dict:
    return {name: getattr(row, name) for name in copyable_columns(kind.model)}


def test_every_kind_is_copied_active_rows_only_and_the_source_is_untouched(
    company, other_company, newco
):
    _fill(company)
    _fill(other_company, tag="vite ")  # a third party whose rows must never move
    before_other = {
        s: k.model.objects.filter(company=other_company).count() for s, k in KINDS.items()
    }
    result = run(newco, ALL_COPY)["masters"]
    for slug, kind in KINDS.items():
        assert result[slug]["created"] == 2, slug
        assert result[slug]["skipped"] == 0, slug
        mine = kind.model.objects.filter(company=newco)
        theirs = kind.model.objects.filter(company=company, status="active")
        assert mine.count() == 2 and all(r.status == "active" for r in mine), slug
        assert sorted(map(lambda r: sorted(_content(kind, r).items()), mine), key=str) == sorted(
            map(lambda r: sorted(_content(kind, r).items()), theirs), key=str
        ), slug
        assert not set(mine.values_list("pk", flat=True)) & set(
            kind.model.objects.filter(company=company).values_list("pk", flat=True)
        ), slug
        assert kind.model.objects.filter(company=company).count() == 3, slug  # source unchanged
        assert kind.model.objects.filter(company=other_company).count() == before_other[slug]
    assert result["answer-lists"]["items_created"] == 3


def test_copying_every_kind_twice_creates_nothing_more(company, newco):
    _fill(company)
    run(newco, ALL_COPY)
    counts = {s: k.model.objects.filter(company=newco).count() for s, k in KINDS.items()}
    again = run(newco, ALL_COPY)["masters"]
    for slug, kind in KINDS.items():
        assert again[slug]["created"] == 0 and again[slug]["skipped"] == 2, slug
        assert kind.model.objects.filter(company=newco).count() == counts[slug], slug
    assert again["answer-lists"]["items_created"] == 0
    assert AnswerListItem.objects.filter(company=newco).count() == 3


def test_answer_list_items_keep_their_order_and_belong_to_the_new_list(company, newco):
    _fill(company)
    run(
        newco,
        {"masters": {"choices": [{"kind": "answer-lists", "mode": "copy", "source": "vdtc"}]}},
    )
    new_list = AnswerList.objects.get(company=newco, name="answer-lists 1")
    items = list(new_list.items.all())
    assert [i.label for i in items] == ["Zero", "One", "Two"]
    assert all(i.company_id == newco.pk and i.answer_list_id == new_list.pk for i in items)
    source_items = AnswerListItem.objects.filter(answer_list__company=company)
    assert not {i.pk for i in items} & {i.pk for i in source_items}
    assert source_items.count() == 3
    # The second list had no items and is copied empty.
    assert AnswerList.objects.get(company=newco, name="answer-lists 2").items.count() == 0


def test_a_clashing_answer_list_is_skipped_with_its_items(company, newco):
    _fill(company)
    mine = AnswerList.objects.create(company=newco, name="ANSWER-LISTS 1")
    AnswerListItem.objects.create(company=newco, answer_list=mine, label="Mine", position=0)
    result = run(
        newco,
        {"masters": {"choices": [{"kind": "answer-lists", "mode": "copy", "source": "vdtc"}]}},
    )["masters"]["answer-lists"]
    assert result["created"] == 1 and result["skipped"] == 1 and result["items_created"] == 0
    assert [i.label for i in mine.items.all()] == ["Mine"]  # never merged into


def test_the_same_reason_may_exist_in_two_categories_and_clashes_only_within_one(company, newco):
    for category in ("offer_decline", "candidate_withdraw"):
        ReasonOption.objects.create(company=company, category=category, label="Personal reasons")
    ReasonOption.objects.create(company=newco, category="offer_decline", label="personal REASONS")
    result = run(
        newco, {"masters": {"choices": [{"kind": "reasons", "mode": "copy", "source": "vdtc"}]}}
    )["masters"]["reasons"]
    assert result["created"] == 1 and result["skipped"] == 1
    assert ReasonOption.objects.filter(company=newco).count() == 2


@pytest.mark.parametrize("slug", ["qualifications", "reasons", "rejection-reasons"])
def test_standard_sets_of_the_new_kinds_run_twice(newco, slug):
    options = {"masters": {"choices": [{"kind": slug, "mode": "standard"}]}}
    first = run(newco, options)["masters"][slug]
    assert first["created"] > 0
    again = run(newco, options)["masters"][slug]
    assert again["created"] == 0 and again["skipped"] == first["created"]
    assert KINDS[slug].model.objects.filter(company=newco).count() == first["created"]


def test_standard_reasons_cover_every_category(newco):
    run(newco, {"masters": {"choices": [{"kind": "reasons", "mode": "standard"}]}})
    categories = set(ReasonOption.objects.filter(company=newco).values_list("category", flat=True))
    assert categories == {c for c, _ in REASON_CATEGORIES}


@pytest.mark.parametrize(
    "slug", ["skills", "answer-lists", "signatories", "departments", "locations"]
)
def test_kinds_without_a_standard_set_refuse_it(newco, slug):
    with pytest.raises(ValidationFailed) as caught:
        run(newco, {"masters": {"choices": [{"kind": slug, "mode": "standard"}]}})
    assert "masters.0.mode" in caught.value.field_errors


def test_the_new_kinds_default_to_empty(newco):
    run(newco, {})
    for slug in ("skills", "qualifications", "answer-lists", "reasons", "signatories"):
        assert not KINDS[slug].model.objects.filter(company=newco).exists(), slug
