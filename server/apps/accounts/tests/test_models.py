import pytest
from django.db import IntegrityError, transaction

from apps.accounts.models import AuthSession, CompanyMembership, User
from apps.companies.models import Company
from apps.masters.models import Department
from core.errors import ValidationFailed

pytestmark = pytest.mark.django_db


def make_user(email="Ravi@VDTC.co.in", emp="E1", **kw):
    return User.objects.create_user(
        email, "a-long-test-password", full_name="Ravi", employee_id=emp, **kw
    )


def make_company(slug="vdtc", code="VDTC", **kw):
    return Company.objects.create(name=slug.upper(), slug=slug, code=code, **kw)


def test_email_is_lower_cased_and_trimmed():
    user = make_user("  Ravi@VDTC.Co.In ")
    assert user.email == "ravi@vdtc.co.in"
    assert User.objects.get_by_natural_key("RAVI@vdtc.co.in") == user


def test_email_unique_case_insensitively_via_lowercasing():
    make_user("a@x.com")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_user("A@X.com", emp="E2")


def test_db_rejects_uppercase_email_written_around_save():
    user = make_user("a@x.com")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.filter(pk=user.pk).update(email="A@X.com")


def test_employee_id_is_required_and_unique():
    make_user("a@x.com", emp="E1")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_user("b@x.com", emp="E1")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_user("c@x.com", "pw-long-enough-1")  # employee_id is not optional


def test_user_defaults_and_activation():
    user = make_user()
    assert user.id.version == 7
    assert user.is_active and not user.is_technical_admin and user.auth_version == 1
    assert user.must_change_password is False and user.check_password("a-long-test-password")
    user.status = "inactive"
    assert not user.is_active


def test_unusable_password_when_none_given():
    user = User.objects.create_user("n@x.com", None, full_name="N", employee_id="E9")
    assert not user.has_usable_password()


def test_create_superuser_is_technical_admin():
    user = User.objects.create_superuser(
        "t@x.com", "pw-long-enough-1", full_name="T", employee_id="T1"
    )
    assert user.is_technical_admin


def test_company_code_upper_and_slug_lower():
    company = make_company("Vite", "vite")
    assert company.code == "VITE" and company.slug == "vite"
    assert (
        company.brand_tokens["primary"] == "#1B2A4A" and company.brand_tokens["accent"] == "#E8692E"
    )
    assert "true" in company.declaration_text
    assert company.allowed_email_domains == [] and company.setup_complete is False


def test_company_code_and_slug_unique():
    make_company("a", "AA")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_company("b", "AA")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_company("a", "BB")


def test_company_normalises_domains_and_origins():
    company = make_company(
        allowed_email_domains=["VDTC.co.in ", "vdtc.co.in"], allowed_origins=["https://vdtc.co.in/"]
    )
    assert company.allowed_email_domains == ["vdtc.co.in"]
    assert company.allowed_origins == ["https://vdtc.co.in"]


def test_membership_roles_are_validated_and_sorted():
    user, company = make_user(), make_company()
    member = CompanyMembership.objects.create(
        user=user, company=company, roles=["recruiter", "hr_admin", "hr_admin"]
    )
    assert member.roles == ["hr_admin", "recruiter"]
    with pytest.raises(ValidationFailed) as caught:
        CompanyMembership.objects.create(
            user=user, company=make_company("o", "OO"), roles=["god_mode"]
        )
    assert caught.value.code == "VALIDATION_ERROR" and "roles" in caught.value.field_errors


def test_one_default_membership_per_user():
    user = make_user()
    a, b = make_company("a", "AA"), make_company("b", "BB")
    CompanyMembership.objects.create(user=user, company=a, roles=["hr_admin"], is_default=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        CompanyMembership.objects.create(user=user, company=b, roles=["hr_admin"], is_default=True)
    CompanyMembership.objects.create(user=user, company=b, roles=["hr_admin"], is_default=False)


def test_unique_active_membership_per_user_company():
    user, company = make_user(), make_company()
    first = CompanyMembership.objects.create(user=user, company=company, roles=["recruiter"])
    with pytest.raises(IntegrityError), transaction.atomic():
        CompanyMembership.objects.create(user=user, company=company, roles=["hr_admin"])
    first.status = "inactive"
    first.save()
    CompanyMembership.objects.create(
        user=user, company=company, roles=["hr_admin"]
    )  # history allowed


def test_membership_departments_many_to_many():
    user, company = make_user(), make_company()
    dept = Department.objects.create(company=company, name="Audit", code="aud")
    assert dept.code == "AUD"
    member = CompanyMembership.objects.create(user=user, company=company, roles=["hiring_manager"])
    member.departments.add(dept)
    assert list(member.departments.all()) == [dept]


def test_department_code_unique_per_company():
    a, b = make_company("a", "AA"), make_company("b", "BB")
    Department.objects.create(company=a, name="Audit", code="AUD")
    Department.objects.create(company=b, name="Audit", code="AUD")  # other company: fine
    with pytest.raises(IntegrityError), transaction.atomic():
        Department.objects.create(company=a, name="Another", code="AUD")


def test_auth_session_defaults():
    from django.utils import timezone

    user = make_user()
    now = timezone.now()
    session = AuthSession.objects.create(
        user=user, login_at=now, absolute_expires_at=now, last_seen_at=now
    )
    assert session.id.version == 7 and session.rotated_hashes == [] and session.revoked_at is None
