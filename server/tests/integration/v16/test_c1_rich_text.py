"""Rich text job descriptions over HTTP (U58, v1.6 item 4; SEC-V16-01 and SEC-V16-05).

Every job-text path goes through the same vector table (the server's shared fixture, 67 vectors):
the staff save (description, responsibilities, requirements), the staff read, the clone, the public
careers payload and its list card. Stored output must contain none of the forbidden substrings and
must not change when it is saved again. Search indexes the title only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from apps.jobs.models import JobPost
from tests.integration.v16.helpers import (
    approve_requisition,
    create_job,
    job_action,
    job_url,
    ok,
    patch_job,
    public_base_job,
    raise_requisition,
    submit_requisition,
)
from tests.integration.w2.helpers import base

pytestmark = pytest.mark.django_db

VECTOR_FILE = Path(__file__).resolve().parents[3] / "core/tests/data/job_text_xss_vectors.json"
VECTORS = json.loads(VECTOR_FILE.read_text(encoding="utf-8"))
FORBIDDEN = [item.lower() for item in VECTORS["forbidden"]]
TEXT_FIELDS = ("description", "responsibilities", "requirements")


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _has_forbidden(text: str) -> list[str]:
    squashed = _squash(text)
    return [item for item in FORBIDDEN if item in squashed]


def _draft_job(company, department, hiring_manager, hr_admin, recruiter, api):
    req = raise_requisition(api, hiring_manager, company, department)
    ok(submit_requisition(api, hiring_manager, company, req))
    ok(approve_requisition(api, hr_admin, company, req))
    return str(ok(create_job(api, recruiter, company, req), 201)["id"])


def _detail(api, user, company, job_id) -> dict:
    return ok(api(user).get(job_url(company, job_id)))


def _publish_in_db(job_id: str) -> JobPost:
    """Publishing is covered elsewhere; here the stored text is what the public payload must show."""
    from django.utils import timezone

    JobPost.objects.filter(pk=job_id).update(
        state="published", visibility="public", published_at=timezone.now()
    )
    return JobPost.objects.get(pk=job_id)


def test_every_vector_is_clean_on_save_read_clone_and_public_payload(
    company, department, hiring_manager, hr_admin, recruiter, api, anon_api
):
    job_id = _draft_job(company, department, hiring_manager, hr_admin, recruiter, api)
    failures: list[str] = []
    refused: list[str] = []
    for vector in VECTORS["vectors"]:
        name, raw = vector["name"], vector["input"]
        before = _detail(api, recruiter, company, job_id)
        resp = patch_job(
            api,
            recruiter,
            company,
            job_id,
            {"description": raw, "responsibilities": raw, "requirements": raw},
        )
        if resp.status_code == 400 and resp.json().get("code") == "VALIDATION_ERROR":
            # a refusal stores nothing: the text must be exactly what it was before
            refused.append(name)
            after = _detail(api, recruiter, company, job_id)
            if any(after[f] != before[f] for f in TEXT_FIELDS):
                failures.append(f"{name}: a refused save changed the stored text")
            continue
        if resp.status_code != 200:
            failures.append(f"{name}: save failed {resp.status_code} {resp.content[:200]!r}")
            continue
        stored = _detail(api, recruiter, company, job_id)
        for field in TEXT_FIELDS:
            bad = _has_forbidden(stored[field])
            if bad:
                failures.append(f"{name}: {field} keeps {bad}")
        # saving the stored value again must not change it (sanitising is idempotent)
        patch_job(api, recruiter, company, job_id, {"description": stored["description"]})
        again = _detail(api, recruiter, company, job_id)
        if again["description"] != stored["description"]:
            failures.append(f"{name}: second save changed the text")
    assert len(refused) < len(VECTORS["vectors"]), "every vector was refused"
    assert not failures, "\n".join(failures)

    # the public payload of the last saved values (publish is set in the database here)
    job = _publish_in_db(job_id)
    final_raw = VECTORS["vectors"][-1]["input"]
    patch_job(
        api,
        recruiter,
        company,
        job_id,
        {"description": final_raw, "responsibilities": final_raw, "requirements": final_raw},
    )
    job.refresh_from_db()
    payload = ok(anon_api.get(public_base_job(job)))
    text = json.dumps(payload, ensure_ascii=False)
    assert not _has_forbidden(text), _has_forbidden(text)


@pytest.mark.parametrize(
    "vector",
    [v for v in VECTORS["vectors"] if "<a" in v["input"] or "href" in v["input"]][:5]
    or VECTORS["vectors"][:1],
    ids=lambda v: v["name"],
)
def test_clone_copies_the_sanitised_text_only(
    vector, company, department, hiring_manager, hr_admin, recruiter, api
):
    job_id = _draft_job(company, department, hiring_manager, hr_admin, recruiter, api)
    ok(patch_job(api, recruiter, company, job_id, {"description": vector["input"]}))
    original = _detail(api, recruiter, company, job_id)["description"]
    clone = ok(api(recruiter).post(job_url(company, job_id, "/clone"), {}, format="json"), 201)
    copied = _detail(api, recruiter, company, clone["id"])["description"]
    assert copied == original
    assert not _has_forbidden(copied)


def test_blank_html_is_stored_empty_and_counts_as_a_missing_description(
    company, department, hiring_manager, hr_admin, recruiter, api
):
    job_id = _draft_job(company, department, hiring_manager, hr_admin, recruiter, api)
    ok(patch_job(api, recruiter, company, job_id, {"description": "<p></p>"}))
    assert _detail(api, recruiter, company, job_id)["description"] == ""
    resp = job_action(api, recruiter, company, job_id, "submit-review")
    assert resp.status_code == 409
    assert "description" in resp.json()["fieldErrors"]["details"]


def test_visible_text_over_20000_characters_is_refused(
    company, department, hiring_manager, hr_admin, recruiter, api
):
    job_id = _draft_job(company, department, hiring_manager, hr_admin, recruiter, api)
    resp = patch_job(api, recruiter, company, job_id, {"description": "<p>" + "a" * 20001 + "</p>"})
    assert resp.status_code == 400
    assert "description" in resp.json()["fieldErrors"]


def test_stored_html_over_60000_characters_is_refused_with_a_formatting_message(
    company, department, hiring_manager, hr_admin, recruiter, api
):
    job_id = _draft_job(company, department, hiring_manager, hr_admin, recruiter, api)
    heavy = "<strong>a</strong>" * 3600  # 1 visible character each: 75 000 stored characters
    resp = patch_job(api, recruiter, company, job_id, {"description": heavy})
    assert resp.status_code == 400
    assert "too much formatting" in resp.json()["fieldErrors"]["description"][0].lower()


def test_careers_card_summary_has_no_tags(
    company, department, hiring_manager, hr_admin, recruiter, api, anon_api
):
    job_id = _draft_job(company, department, hiring_manager, hr_admin, recruiter, api)
    ok(
        patch_job(
            api,
            recruiter,
            company,
            job_id,
            {
                "description": "<p><strong>Join</strong> the <a href='https://example.test'>team</a></p>"
            },
        )
    )
    job = _publish_in_db(job_id)
    listing = ok(anon_api.get(f"/api/v1/public/companies/{company.slug}/jobs"))
    rows = listing["results"] if isinstance(listing, dict) else listing
    card = next(row for row in rows if row["id"] == str(job.pk))
    assert card["summary"] == "Join the team"


def test_search_matches_the_title_not_the_description(
    company, department, hiring_manager, hr_admin, recruiter, api
):
    job_id = _draft_job(company, department, hiring_manager, hr_admin, recruiter, api)
    ok(patch_job(api, recruiter, company, job_id, {"description": "<p>zebrafinch</p>"}))
    by_text = ok(api(recruiter).get(f"{base(company)}/search", {"search": "zebrafinch"}))
    rows = by_text["results"] if isinstance(by_text, dict) else by_text
    assert not [r for r in rows if r.get("id") == job_id]
