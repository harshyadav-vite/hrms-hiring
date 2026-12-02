"""Clone (F08) and the QR code (F14): runs-twice, hooks in one transaction, permission matrix,
QR round trip."""

import struct
import zlib

import pytest
import segno
from django.conf import settings

from apps.companies.models import SenderAddress
from apps.jobs.factories import JobPostFactory
from apps.jobs.models import JobPost
from apps.masters.models import Department
from apps.requisitions.factories import (
    EmploymentTypeFactory,
    LocationFactory,
    RequisitionFactory,
    member,
)
from core.errors import Conflict
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/jobs"


@pytest.fixture
def source(company, department, hiring_manager):
    et = EmploymentTypeFactory(company=company)
    sender = SenderAddress.objects.create(
        company=company, from_name="HR", from_email="hr@vdtc.co.in"
    )
    job = JobPostFactory(
        company=company,
        requisition__department=department,
        state="published",
        title="Senior Auditor",
        slug="senior-auditor",
        employment_type=et,
        exp_min_years=2,
        exp_min_months=6,
        exp_max_years=6,
        exp_max_months=0,
        openings=2,
        salary_min=500000,
        salary_max=800000,
        show_salary=True,
        description="Lead audits.",
        responsibilities="Plan.",
        requirements="CA.",
        skills=["Audit", "Tally"],
        hiring_manager=hiring_manager,
        score_max=5,
        rounds=[{"no": 1, "name": "Technical"}, {"no": 2, "name": "Partner"}],
        default_sender_id=sender.pk,
        visibility="link_only",
        one_application_per_email=False,
        confirmation_message="Thanks.",
        locations=[
            LocationFactory(company=company, name="Delhi"),
            LocationFactory(company=company, name="Pune"),
        ],
    )
    import datetime as dt

    from django.utils import timezone

    JobPost.objects.filter(pk=job.pk).update(
        closing_at=timezone.now() + dt.timedelta(days=9), hired_count=1
    )
    job.recruiters.set([member(company, ["recruiter"])])
    return JobPost.objects.get(pk=job.pk)


def clone(api, user, job):
    return api(user).post(f"{BASE}/{job.pk}/clone", {}, format="json")


# --- clone ----------------------------------------------------------------------------------


def test_clone_copies_what_f08_lists_and_nothing_else(source, hr_admin, api):
    resp = clone(api, hr_admin, source)
    assert resp.status_code == 201, resp.content
    new = JobPost.objects.get(pk=resp.json()["id"])
    assert new.pk != source.pk
    # copied: details, panel, scoring, settings
    for field in (
        "department_id", "employment_type_id", "exp_min_years", "exp_min_months", "exp_max_years",
        "exp_max_months", "openings", "salary_min", "salary_max", "show_salary", "description",
        "responsibilities", "requirements", "skills", "hiring_manager_id", "score_max", "rounds",
        "default_sender_id", "visibility", "one_application_per_email", "confirmation_message",
    ):  # fmt: skip
        assert getattr(new, field) == getattr(source, field), field
    assert set(new.locations.all()) == set(source.locations.all())
    assert set(new.recruiters.all()) == set(source.recruiters.all())
    assert set(new.panel.all()) == set(source.panel.all()) and new.panel.count() == 2
    # not copied: dates, requisition, status, counters, link
    assert new.state == "draft" and new.requisition_id is None
    assert new.closing_at is None and new.published_at is None and new.hired_count == 0
    assert new.slug != source.slug and new.title == "Senior Auditor (copy)"
    assert new.created_by == hr_admin and new.company == source.company
    body = resp.json()
    assert body["requisition"] is None and body["state"] == "draft"
    assert "requisition" in body["readiness"]["details"]  # the user still has to pick one
    source.refresh_from_db()
    assert source.state == "published" and source.hired_count == 1  # the source is untouched
    assert_event("jobs.job.cloned", subject=new)
    assert Event.objects.get(event_type="jobs.job.cloned").payload["source_id"] == str(source.pk)


def test_cloning_twice_gives_two_drafts_each_with_its_own_slug(source, hr_admin, api):
    one = clone(api, hr_admin, source).json()
    two = clone(api, hr_admin, source).json()
    assert one["id"] != two["id"]
    slugs = {source.slug, one["slug"], two["slug"]}
    assert len(slugs) == 3 and (one["slug"], two["slug"]) == (
        "senior-auditor-2",
        "senior-auditor-3",
    )
    assert JobPost.objects.filter(company=source.company).count() == 3


def test_a_clone_waits_for_a_requisition_and_f03_applies_then(
    company, department, source, hr_admin, api
):
    new = clone(api, hr_admin, source).json()
    req = RequisitionFactory(company=company, department=department, openings=1)
    over = api(hr_admin).patch(f"{BASE}/{new['id']}", {"requisitionId": str(req.pk)}, format="json")
    assert_problem(over, 409, "OPENINGS_EXCEEDED")  # the copy asks for 2 openings
    ok = api(hr_admin).patch(
        f"{BASE}/{new['id']}", {"requisitionId": str(req.pk), "openings": 1}, format="json"
    )
    assert ok.status_code == 200 and ok.json()["requisition"]["id"] == str(req.pk)


@pytest.mark.parametrize(
    "state", ["draft", "in_review", "approved", "paused", "closed", "archived"]
)
def test_any_state_can_be_cloned_into_a_draft(company, hr_admin, api, state):
    job = JobPostFactory(company=company, state=state)
    resp = clone(api, hr_admin, job)
    assert resp.status_code == 201 and resp.json()["state"] == "draft"


def test_hooks_run_with_source_and_new_job_in_one_transaction(source, hr_admin, api, clone_hooks):
    seen = []

    def hook(*, source_job, new_job, ctx):
        seen.append((source_job.pk, new_job.pk, ctx.company.pk))
        assert new_job.state == "draft" and JobPost.objects.filter(pk=new_job.pk).exists()

    clone_hooks.register("forms", hook)
    clone_hooks.register("documents", lambda **kw: seen.append("documents"))
    new = clone(api, hr_admin, source).json()
    new_pk = JobPost.objects.get(pk=new["id"]).pk
    assert (source.pk, new_pk, source.company_id) in seen
    assert "documents" in seen and len(seen) == 2


def test_a_failing_hook_rolls_the_whole_clone_back(source, hr_admin, api, clone_hooks):
    before = JobPost.objects.count()

    def boom(*, source_job, new_job, ctx):
        raise RuntimeError("the form copy failed")

    clone_hooks.register("forms", boom)
    client = api(hr_admin)
    client.raise_request_exception = False
    resp = client.post(f"{BASE}/{source.pk}/clone", {}, format="json")
    assert resp.status_code == 500
    assert JobPost.objects.count() == before
    assert not Event.objects.filter(event_type="jobs.job.cloned").exists()


def test_a_hook_domain_error_is_reported_and_rolls_back(source, hr_admin, api, clone_hooks):
    def refuse(*, source_job, new_job, ctx):
        raise Conflict("The offer template is archived.", code="CONFLICT")

    clone_hooks.register("offers", refuse)
    before = JobPost.objects.count()
    assert_problem(clone(api, hr_admin, source), 409, "CONFLICT")
    assert JobPost.objects.count() == before


def test_clone_permission_matrix(source, hr_admin, recruiter, hiring_manager, panel_user, outsider):
    url = f"{BASE}/{source.pk}/clone"
    assert_permission_matrix(
        url, "post", allowed=[hr_admin, recruiter, hiring_manager], denied=[panel_user, outsider],
        data_factory=lambda u: {},
    )  # fmt: skip


def test_clone_other_company_and_scope(company, other_company, source, outsider, api):
    assert_other_company_denied(api(outsider), "post", f"{BASE}/{source.pk}/clone", {})
    assert_problem(
        api(outsider).post(f"/api/v1/c/vite/jobs/{source.pk}/clone", {}, format="json"),
        404,
        "NOT_FOUND",
    )
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = member(company, ["hiring_manager"], departments=[other])
    assert_problem(clone(api, hm, source), 404, "NOT_FOUND")
    # on the panel only: visible, but a panel seat is not jobs.create
    source.panel.add(hm)
    assert_problem(clone(api, hm, source), 403, "FORBIDDEN")


# --- QR -------------------------------------------------------------------------------------


def png_matrix(data: bytes) -> list[list[int]]:
    """Decode the 1-bit PNG segno writes into rows of 0/1 (1 = dark), standard library only."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, header, palette = 8, b"", None, None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    width, height, depth, color_type, _c, _f, interlace = header
    assert depth == 1 and interlace == 0 and color_type in (0, 3)
    raw = zlib.decompress(idat)
    stride = (width + 7) // 8
    rows, prev = [], bytearray(stride)
    for y in range(height):
        line = raw[y * (stride + 1) : (y + 1) * (stride + 1)]
        ftype, cur = line[0], bytearray(line[1:])
        for i in range(stride):  # filters work on whole bytes here (bpp = 1 for 1-bit pixels)
            left = cur[i - 1] if i else 0
            up = prev[i]
            corner = prev[i - 1] if i else 0
            if ftype == 1:
                cur[i] = (cur[i] + left) & 255
            elif ftype == 2:
                cur[i] = (cur[i] + up) & 255
            elif ftype == 3:
                cur[i] = (cur[i] + (left + up) // 2) & 255
            elif ftype == 4:
                est = left + up - corner
                pa, pb, pc = abs(est - left), abs(est - up), abs(est - corner)
                pred = left if pa <= pb and pa <= pc else up if pb <= pc else corner
                cur[i] = (cur[i] + pred) & 255
        rows.append([(cur[x // 8] >> (7 - x % 8)) & 1 for x in range(width)])
        prev = cur
    dark_index = 0 if color_type == 3 and palette and palette[0] < 128 else None
    if color_type == 0:  # grayscale: 0 is black
        return [[1 - b for b in row] for row in rows]
    return [[1 if b == dark_index else 0 for b in row] for row in rows]


def test_png_round_trips_to_the_public_url(source, hr_admin, api):
    resp = api(hr_admin).get(f"{BASE}/{source.pk}/qr/png", {"scale": 4})
    assert resp.status_code == 200 and resp["Content-Type"] == "image/png"
    assert (
        "attachment" in resp["Content-Disposition"]
        and "senior-auditor-qr.png" in resp["Content-Disposition"]
    )
    assert resp["X-Content-Type-Options"] == "nosniff" and "no-store" in resp["Cache-Control"]
    url = f"{settings.PUBLIC_URL.rstrip('/')}/careers/vdtc/jobs/{source.slug}"
    expected = segno.make(url, error="m", micro=False)
    scale, border = 4, 4
    rows = png_matrix(resp.content)
    # sample the centre of every module: the picture IS the matrix of the public URL
    modules = [
        [
            rows[(border + y) * scale + scale // 2][(border + x) * scale + scale // 2]
            for x in range(len(expected.matrix[0]))
        ]
        for y in range(len(expected.matrix))
    ]
    assert modules == [list(r) for r in expected.matrix]
    # and it is not the code of any other link
    other = segno.make(url + "x", error="m", micro=False)
    assert [list(r) for r in other.matrix] != modules


def test_svg_matches_a_fresh_render_of_the_public_url(source, hr_admin, api):
    resp = api(hr_admin).get(f"{BASE}/{source.pk}/qr/svg")
    assert resp.status_code == 200 and resp["Content-Type"] == "image/svg+xml"
    text = resp.content.decode()
    assert text.startswith("<svg") and "<script" not in text
    url = f"{settings.PUBLIC_URL.rstrip('/')}/careers/vdtc/jobs/{source.slug}"
    import io

    out = io.BytesIO()
    segno.make(url, error="m", micro=False).save(
        out, kind="svg", scale=10, border=4, xmldecl=False, nl=False
    )
    assert resp.content == out.getvalue()
    second = JobPostFactory(company=source.company, slug="another-post")
    other = api(hr_admin).get(f"{BASE}/{second.pk}/qr/svg")
    assert other.content != resp.content


def test_qr_scale_is_bounded(source, hr_admin, api):
    small = api(hr_admin).get(f"{BASE}/{source.pk}/qr/png", {"scale": 1}).content
    huge = api(hr_admin).get(f"{BASE}/{source.pk}/qr/png", {"scale": 9999})
    assert huge.status_code == 200 and len(huge.content) > len(small)
    assert_problem(
        api(hr_admin).get(f"{BASE}/{source.pk}/qr/png", {"scale": "big"}), 400, "VALIDATION_ERROR"
    )


def test_qr_permissions(
    company, source, hr_admin, recruiter, hiring_manager, panel_user, outsider, api
):
    for fmt in ("png", "svg"):
        url = f"{BASE}/{source.pk}/qr/{fmt}"
        assert_permission_matrix(
            url, "get", allowed=[hr_admin, recruiter, hiring_manager], denied=[panel_user, outsider]
        )
        assert_other_company_denied(api(outsider), "get", url)
        assert_problem(
            api(outsider).get(f"/api/v1/c/vite/jobs/{source.pk}/qr/{fmt}"), 404, "NOT_FOUND"
        )
    other = Department.objects.create(company=company, name="Tax", code="TAX")
    hm = member(company, ["hiring_manager"], departments=[other])
    assert_problem(api(hm).get(f"{BASE}/{source.pk}/qr/png"), 404, "NOT_FOUND")  # not in scope
    source.panel.add(hm)
    assert_problem(api(hm).get(f"{BASE}/{source.pk}/qr/png"), 403, "FORBIDDEN")  # panel seat only
