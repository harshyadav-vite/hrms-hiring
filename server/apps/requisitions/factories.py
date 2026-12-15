"""Test factories (factory_boy) for the requisition / job-post family, plus small factories for
the foreign models every domain test needs (company, user, department, location, employment type,
rejection reason). Import from here; do not re-invent them.

Rules of thumb: pass ``company=`` once and everything built from it shares that company
(``SelfAttribute``); call ``add_member(user, company, roles, departments)`` to give a user a
membership.
"""

from __future__ import annotations

import datetime as dt

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.accounts.models import CompanyMembership, User
from apps.companies.models import Company
from apps.masters.models import Department, EmploymentType, Location, RejectionReason
from apps.requisitions.models import Requisition

TEST_PASSWORD = "Test-Password-123!"


class CompanyFactory(DjangoModelFactory):
    class Meta:
        model = Company
        django_get_or_create = ("slug",)

    name = factory.Sequence(lambda n: f"Company {n}")
    slug = factory.Sequence(lambda n: f"co{n}")
    code = factory.Sequence(lambda n: f"CO{n}")
    allowed_email_domains = factory.LazyAttribute(lambda o: [f"{o.slug}.test"])
    setup_complete = True


class UserFactory(DjangoModelFactory):
    class Meta:
        model = User

    email = factory.Sequence(lambda n: f"person{n}@example.test")
    full_name = factory.Sequence(lambda n: f"Person {n}")
    employee_id = factory.Sequence(lambda n: f"E{n:05d}")

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        return model_class.objects.create_user(
            kwargs.pop("email"), kwargs.pop("password", TEST_PASSWORD), **kwargs
        )


class DepartmentFactory(DjangoModelFactory):
    class Meta:
        model = Department

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"Department {n}")
    code = factory.Sequence(lambda n: f"D{n}")


class LocationFactory(DjangoModelFactory):
    class Meta:
        model = Location

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"Location {n}")


class EmploymentTypeFactory(DjangoModelFactory):
    class Meta:
        model = EmploymentType

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"Full-time {n}")


class RejectionReasonFactory(DjangoModelFactory):
    class Meta:
        model = RejectionReason

    company = factory.SubFactory(CompanyFactory)
    label = factory.Sequence(lambda n: f"Not a fit {n}")


def add_member(user, company, roles=(), departments=()) -> CompanyMembership:
    """Active membership of ``user`` in ``company`` with ``roles`` (and departments)."""
    membership = CompanyMembership.objects.create(
        user=user,
        company=company,
        roles=list(roles),
        is_default=not CompanyMembership.objects.filter(user=user, is_default=True).exists(),
    )
    if departments:
        membership.departments.set(departments)
    return membership


def member(company, roles=(), departments=(), **user_kwargs) -> User:
    """A new user who is a member of ``company`` with ``roles``."""
    user = UserFactory(**user_kwargs)
    add_member(user, company, roles, departments)
    return user


class RequisitionFactory(DjangoModelFactory):
    """An approved requisition (the usual starting point for a job post)."""

    class Meta:
        model = Requisition

    company = factory.SubFactory(CompanyFactory)
    department = factory.SubFactory(DepartmentFactory, company=factory.SelfAttribute("..company"))
    role_title = "Audit Associate"
    grade = "L2"
    openings = 3
    reason = Requisition.REASON_NEW_ROLE
    justification = "Headcount for the new engagement."
    budget_min = 400000
    budget_max = 600000
    target_joining = factory.LazyFunction(lambda: dt.date.today() + dt.timedelta(days=60))
    state = "approved"
    number = factory.Sequence(lambda n: f"REQ-TEST-2026-{n + 1:04d}")
    raised_by = factory.SubFactory(UserFactory)
    decided_by = factory.SubFactory(UserFactory)
    decided_at = factory.LazyFunction(timezone.now)
