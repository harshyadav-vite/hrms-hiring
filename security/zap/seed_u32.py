"""U32 C2: minimal demo data for the ZAP scans on the dev stack (localhost, database hrms_u32 only).

Run from server/ after migrations:  python -I ..\\security\\zap\\seed_u32.py  (see run-zap.ps1)

Creates, idempotently: the VDTC company (management command seed_companies), one HR admin in VDTC (the technical admin is not needed for the scans), and one
published job post with its approved requisition. Records are built with the factories from
apps.requisitions.factories / apps.jobs.factories because the publish workflow needs two approvers,
a form and readiness checks that a scan does not need. Nothing is printed except counts.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[2] / "server"
sys.path.insert(0, str(SERVER))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.companies.models import Company  # noqa: E402
from apps.jobs.models import JobPost  # noqa: E402
from apps.requisitions.factories import (  # noqa: E402
    DepartmentFactory,
    RequisitionFactory,
    add_member,
)

HR_EMAIL = "hr.u32@vdtc.co.in"


def main() -> None:
    call_command("seed_companies", verbosity=0)
    company = Company.objects.get(slug="vdtc")
    if not company.setup_complete:
        company.setup_complete = True
        company.save(update_fields=["setup_complete"])
    hr = User.objects.filter(email=HR_EMAIL).first()
    if hr is None:
        hr = User.objects.create_user(
            HR_EMAIL, "Placeholder-Set-By-Fetch-Token-1!", full_name="U32 HR Admin",
            employee_id="U32-HR-0001",
        )
        add_member(hr, company, ["hr_admin"])
    if not JobPost.objects.filter(company=company, state="published").exists():
        dept = DepartmentFactory(company=company, name="U32 Scan Department", code="U32D")
        req = RequisitionFactory(company=company, department=dept, role_title="U32 Scan Associate", raised_by=hr)
        from apps.jobs.factories import JobPostFactory  # noqa: PLC0415

        JobPostFactory(company=company, requisition=req, title="U32 Scan Associate", state="published",
                       created_by=hr, slug="u32-scan-associate")
    print("seed ok: company, hr admin, published job")


if __name__ == "__main__":
    main()
