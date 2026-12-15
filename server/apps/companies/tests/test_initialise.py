"""The company initialiser registry (U41 C1) and the seed_companies regression."""

import pytest
from django.core.management import call_command

from apps.companies.models import Company
from apps.companies.services.initialise import initialise_company
from apps.masters.models import Department, EmploymentType, Location, RejectionReason
from core import registries
from core.errors import ValidationFailed
from core.models import Event
from core.tenancy import system_context

pytestmark = pytest.mark.django_db


@pytest.fixture
def new_company(db):
    return Company.objects.create(name="Newco", slug="newco", code="NEWCO")


def run(company, options=None, ctx=None):
    return initialise_company(
        company, options=options, ctx=ctx or system_context(company, source="system")
    )


def test_masters_initialiser_is_registered_and_runs_first():
    assert "masters" in registries.company_initialisers.names()
    assert registries.company_initialisers.names()[0] == "masters"


def test_default_options_give_standard_employment_types_and_rejection_reasons(new_company):
    result = run(new_company)
    assert result["masters"]["employment-types"]["created"] == 6
    assert result["masters"]["rejection-reasons"]["created"] > 0
    assert result["masters"]["departments"] == {"mode": "empty"}
    assert not Department.objects.filter(company=new_company).exists()
    assert not Location.objects.filter(company=new_company).exists()


def test_initialise_runs_twice_without_duplicates(new_company):
    run(new_company)
    counts = (
        EmploymentType.objects.filter(company=new_company).count(),
        RejectionReason.objects.filter(company=new_company).count(),
    )
    again = run(new_company)
    assert again["masters"]["employment-types"]["created"] == 0
    assert again["masters"]["rejection-reasons"]["created"] == 0
    assert counts == (
        EmploymentType.objects.filter(company=new_company).count(),
        RejectionReason.objects.filter(company=new_company).count(),
    )


def test_an_unknown_initialiser_name_is_a_programming_error(new_company):
    with pytest.raises(ValueError, match="No company initialiser"):
        run(new_company, {"nonsense": {}})


def test_all_or_nothing_when_one_initialiser_fails(new_company):
    def boom(company, *, options, ctx, request=None):
        raise ValidationFailed("nope")

    registries.company_initialisers.register("zz-test-boom", boom, order=999)
    try:
        with pytest.raises(ValidationFailed):
            run(new_company)
    finally:
        registries.company_initialisers._items.pop("zz-test-boom")
    assert not EmploymentType.objects.filter(company=new_company).exists()
    assert not Event.objects.filter(company=new_company).exists()


def test_a_later_initialiser_can_be_added_without_touching_the_companies_app(new_company):
    seen = []

    def extra(company, *, options, ctx, request=None):
        seen.append((company.slug, options))
        return {"ok": True}

    registries.company_initialisers.register("zz-test-extra", extra, order=500)
    try:
        result = run(new_company, {"zz-test-extra": {"x": 1}})
    finally:
        registries.company_initialisers._items.pop("zz-test-extra")
    assert seen == [("newco", {"x": 1})]
    assert result["zz-test-extra"] == {"ok": True}


def test_the_run_is_recorded_in_the_event_log(new_company):
    run(new_company)
    assert Event.objects.filter(
        event_type="companies.company.initialised", company=new_company
    ).exists()
    assert Event.objects.filter(event_type="companies.init.masters", company=new_company).exists()


# --- seed_companies regression: VDTC and Vite come out as before ---------------------------


def test_seed_companies_result_is_unchanged():
    call_command("seed_companies")
    vdtc = Company.objects.get(slug="vdtc")
    assert (vdtc.code, vdtc.name, vdtc.allowed_email_domains) == (
        "VDTC",
        "V. D. Tiwari & Co.",
        ["vdtc.co.in"],
    )
    assert vdtc.allowed_origins == ["https://vdtc.co.in", "https://www.vdtc.co.in"]
    vite = Company.objects.get(slug="vite")
    assert (vite.code, vite.allowed_email_domains) == ("VITE", ["vite.co.in"])
    for company in (vdtc, vite):
        names = set(EmploymentType.objects.filter(company=company).values_list("name", flat=True))
        assert names == {
            "Full-time",
            "Part-time",
            "Contract",
            "Internship",
            "Articleship",
            "Trainee",
        }
        assert not RejectionReason.objects.filter(company=company).exists()
        assert not Department.objects.filter(company=company).exists()


def test_seed_companies_runs_twice_and_never_overwrites_edits():
    call_command("seed_companies")
    Company.objects.filter(slug="vdtc").update(name="Edited name")
    EmploymentType.objects.filter(company__slug="vdtc", name="Trainee").update(status="inactive")
    call_command("seed_companies")
    assert Company.objects.get(slug="vdtc").name == "Edited name"
    assert EmploymentType.objects.filter(company__slug="vdtc").count() == 6
    assert EmploymentType.objects.filter(
        company__slug="vdtc", name="Trainee", status="inactive"
    ).exists()
