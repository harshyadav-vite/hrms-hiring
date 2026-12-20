"""``seed_demo``: the orchestrator. One company after the other, each step through the services."""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import CommandError

from apps.accounts.models import CompanyMembership, User
from apps.companies.models import Company
from apps.messaging.services.templates import seed_templates
from apps.ops.demo import content, foundation, jobs, marks
from apps.ops.demo.foundation import CompanyBundle
from apps.ops.demo.guard import assert_dev_only, demo_runtime
from apps.ops.demo.pipeline import Pipeline, build_plan
from apps.ops.demo.tally import Tally
from core.env import ROOT_DIR
from core.tenancy import build_context

ORDER = ("vdtc", "vite")
SIZES = ("small", "normal")
DEFAULT_LOGINS = ROOT_DIR / "var" / "demo-logins.txt"  # var/ is git-ignored


def technical_admin() -> User:
    admin = (
        User.objects.filter(is_technical_admin=True, status=User.STATUS_ACTIVE)
        .order_by("created_at")
        .first()
    )
    if admin is None:
        raise CommandError("There is no technical admin yet. Run bootstrap_technical_admin first.")
    return admin


def _bundle(slug: str, tech: User) -> CompanyBundle:
    company = Company.objects.filter(slug=slug, status="active").first()
    if company is None:
        raise CommandError(f"Company '{slug}' does not exist. Run seed_companies first.")
    bundle = CompanyBundle(company=company, cfg=content.COMPANIES[slug], tech=tech)
    bundle.ctx_tech = build_context(tech, company, source="system")
    return bundle


def seed(companies: list[str], size: str, *, logins_path: Path | None = DEFAULT_LOGINS) -> Tally:
    """Create the demo data. Safe to run again: nothing that exists is created twice."""
    assert_dev_only()
    if size not in SIZES:
        raise CommandError(f"--size must be one of {', '.join(SIZES)}.")
    foundation._demo_password()  # refuse early when DEMO_PASSWORD is not set
    tech = technical_admin()
    tally = Tally()
    with demo_runtime():
        for slug in [s for s in ORDER if s in companies]:
            seed_company(_bundle(slug, tech), tally, size, ORDER.index(slug))
    if logins_path is not None:
        write_logins(logins_path)
    return tally


def seed_company(c: CompanyBundle, tally: Tally, size: str, index: int) -> None:
    seed_templates(c.company)  # J01: the ten candidate emails, wording editable in the app
    foundation.ensure_mail_setup(c, tally)
    foundation.ensure_masters(c, tally)
    foundation.ensure_v16_masters(c, tally)
    foundation.ensure_users(c, tally, index)
    foundation.ensure_custom_stage(c, tally)
    foundation.ensure_requisitions(c, tally)
    foundation.ensure_rehire_defaults(c, tally)
    foundation.ensure_offer_template(c, tally)
    posts = {key: jobs.ensure_job(c, key, tally) for key in ("a", "b", "c")}
    Pipeline(c, posts, tally).run(build_plan(c.slug, size))
    jobs.close_job(c, posts["c"])


def write_logins(path: Path) -> None:
    """Who can sign in, and the one shared password, in a git-ignored file (never printed)."""
    password = foundation._demo_password()
    lines = [
        "HRMS demo logins (dev only). Created by seed_demo; do not commit.",
        f"Password for every demo user: {password}",
        "",
    ]
    ids = marks.alive_ids("accounts.user")
    for user in User.objects.filter(pk__in=ids).order_by("email"):
        places = ", ".join(
            f"{m.company.slug}: {'/'.join(m.roles)}"
            for m in CompanyMembership.objects.filter(user=user, status="active").select_related(
                "company"
            )
        )
        lines.append(f"{user.email:32} {user.employee_id:10} {places}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
