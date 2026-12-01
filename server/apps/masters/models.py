"""Master lists per company. CRUD screens and employment-type seeding are U09."""

from __future__ import annotations

from django.db import models
from django.db.models.functions import Lower, Upper

from core.base_models import ActivationMixin, BaseModel, CompanyOwned


class Department(BaseModel, ActivationMixin, CompanyOwned):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=16)  # used in application numbers: VDTC-AUD-2026-0042

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "code"], name="department_unique_company_code"
            ),
            models.CheckConstraint(
                condition=models.Q(code=Upper("code")), name="department_code_upper"
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        self.code = (self.code or "").strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class Location(BaseModel, ActivationMixin, CompanyOwned):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=16, blank=True, default="")

    class Meta:
        constraints = [
            # Names are unique ignoring case, enforced by the database (AS-70).
            models.UniqueConstraint(
                "company", Lower("name"), name="location_unique_company_name_ci"
            ),
            models.CheckConstraint(
                condition=models.Q(code=Upper("code")), name="location_code_upper"
            ),
            # A code is optional; when given it is unique per company (AS-65).
            models.UniqueConstraint(
                fields=["company", "code"],
                condition=~models.Q(code=""),
                name="location_unique_company_code",
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        self.code = (self.code or "").strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class EmploymentType(BaseModel, ActivationMixin, CompanyOwned):
    name = models.CharField(max_length=80)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", Lower("name"), name="employmenttype_unique_company_name_ci"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class RejectionReason(BaseModel, ActivationMixin, CompanyOwned):
    label = models.CharField(max_length=200)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", Lower("label"), name="rejectionreason_unique_company_label_ci"
            ),
        ]

    def __str__(self) -> str:
        return self.label
