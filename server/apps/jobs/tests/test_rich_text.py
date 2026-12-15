"""Rich-text job texts (unit U47): sanitised on save, limits, blank handling, no re-review on a
no-op save, the XSS vector table through the real endpoint, the public payload."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from apps.jobs.factories import JobPostFactory
from apps.jobs.models import JobPost, JobReview
from apps.jobs.selectors import details_missing
from core.models import Event
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/jobs"
FIELDS = ("description", "responsibilities", "requirements")
VECTORS = json.loads(
    (Path(__file__).parents[3] / "core" / "tests" / "data" / "job_text_xss_vectors.json").read_text(
        encoding="utf-8"
    )
)


def make_job(company, **kwargs):
    kwargs.setdefault("state", "draft")
    return JobPostFactory(company=company, **kwargs)


def patch(api, user, job, body):
    return api(user).patch(f"{BASE}/{job.pk}", body, format="json")


def test_all_three_fields_are_sanitised_on_save_and_in_the_response(company, hr_admin, api):
    job = make_job(company)
    dirty = (
        '<h3 class="x">Role</h3><p onclick="a()">Hi <strong>you</strong>'
        '<script>alert(1)</script><img src=x onerror=alert(1)></p>'
        '<ul><li style="a">one</li></ul><a href="javascript:alert(1)">bad</a>'
        '<a href="https://ok.test/p?a=1&b=2" target="_blank">good</a>'
    )
    clean = (
        "<h3>Role</h3><p>Hi <strong>you</strong></p><ul><li>one</li></ul><a>bad</a>"
        '<a href="https://ok.test/p?a=1&amp;b=2">good</a>'
    )
    resp = patch(api, hr_admin, job, {f: dirty for f in FIELDS})
    assert resp.status_code == 200, resp.content
    body = resp.json()
    job.refresh_from_db()
    for field in FIELDS:
        assert body[field] == clean
        assert getattr(job, field) == clean
    # the audit event keeps the sanitised value, never the raw input
    event = Event.objects.filter(event_type="jobs.job.updated", subject_id=job.pk).get()
    dumped = json.dumps(event.payload)
    assert "alert" not in dumped and "onerror" not in dumped
    assert event.payload["after"]["description"] == clean


def test_plain_text_sent_by_an_old_client_is_escaped_not_trusted(company, hr_admin, api):
    job = make_job(company)
    resp = patch(api, hr_admin, job, {"description": "Pay > 5 & < 9\nSecond <b>line</b>"})
    assert resp.status_code == 200
    job.refresh_from_db()
    assert job.description == "Pay &gt; 5 &amp; &lt; 9\nSecond line"


@pytest.mark.parametrize("vector", VECTORS["vectors"], ids=lambda v: v["name"])
def test_xss_vectors_through_the_endpoint_never_reach_storage_or_the_detail(
    company, hr_admin, api, vector
):
    job = make_job(company)
    resp = patch(api, hr_admin, job, {f: vector["input"] for f in FIELDS})
    assert resp.status_code in (200, 400), resp.content
    job.refresh_from_db()
    detail = api(hr_admin).get(f"{BASE}/{job.pk}").json()
    for field in FIELDS:
        for value in (getattr(job, field), detail[field]):
            flat = re.sub(r"[\s\x00-\x20]+", "", value).lower()
            for needle in VECTORS["forbidden"]:
                assert needle not in flat, (vector["name"], value)


@pytest.mark.parametrize("blank", ["", "   ", "<p></p>", "<p><br></p>", "<p>&nbsp;</p>", "<div></div>"])
def test_blank_looking_html_is_stored_as_empty(company, hr_admin, api, blank):
    job = make_job(company, description="<p>was here</p>")
    resp = patch(api, hr_admin, job, {"description": blank})
    assert resp.status_code == 200
    job.refresh_from_db()
    assert job.description == ""
    assert resp.json()["description"] == ""


def test_details_missing_treats_empty_html_as_empty(company):
    for blank in ("", "<p></p>", "<p><br></p>", "<p>&nbsp;</p>"):
        job = make_job(company, description=blank)
        assert "description" in details_missing(job), blank
    assert "description" not in details_missing(make_job(company, description="<p>Real</p>"))
    assert "description" not in details_missing(make_job(company, description="Legacy text"))


def test_the_visible_text_limit_is_20000_and_markup_does_not_count(company, hr_admin, api):
    job = make_job(company)
    ok = "<p>" + "a" * 20_000 + "</p>"
    assert patch(api, hr_admin, job, {"description": ok}).status_code == 200
    body = assert_problem(
        patch(api, hr_admin, job, {"description": "<p>" + "a" * 20_001 + "</p>"}),
        400,
        "VALIDATION_ERROR",
    )
    assert body["fieldErrors"]["description"] == ["Keep this under 20,000 characters."]
    # 3000 characters of text spread over a lot of markup is fine while the HTML stays small
    markup = "<strong>a</strong>" * 3000
    assert len(markup) < 60_000
    assert patch(api, hr_admin, job, {"requirements": markup}).status_code == 200


def test_the_stored_html_limit_is_60000(company, hr_admin, api):
    job = make_job(company)
    too_much = "<strong>a</strong>" * 3_400  # 61 200 characters of HTML, 3 400 of text
    assert len(too_much) > 60_000
    body = assert_problem(
        patch(api, hr_admin, job, {"responsibilities": too_much}), 400, "VALIDATION_ERROR"
    )
    assert body["fieldErrors"]["responsibilities"] == [
        "This text has too much formatting; simplify it."
    ]
    job.refresh_from_db()
    assert job.responsibilities == ""


def test_a_body_over_the_serializer_bound_fails_before_any_work(company, hr_admin, api):
    job = make_job(company)
    resp = patch(api, hr_admin, job, {"description": "x" * 100_001})
    assert resp.status_code == 400
    job.refresh_from_db()
    assert job.description == job.description.strip() and len(job.description) < 100_000


def test_a_failed_save_changes_nothing_at_all(company, hr_admin, api):
    job = make_job(company, title="Keep me", description="<p>keep</p>")
    resp = patch(
        api, hr_admin, job, {"title": "New title", "description": "<p>" + "a" * 20_001 + "</p>"}
    )
    assert resp.status_code == 400
    job.refresh_from_db()
    assert (job.title, job.description) == ("Keep me", "<p>keep</p>")


@pytest.mark.parametrize("state", ["approved", "published", "paused"])
def test_a_no_op_save_does_not_send_a_live_post_back_to_review(company, hr_admin, api, state):
    job = make_job(company, state=state, description="<p>Same <strong>text</strong></p>")
    before = Event.objects.filter(event_type="jobs.job.updated").count()
    # the same content, written the way another editor would: extra attributes, a comment
    resp = patch(
        api,
        hr_admin,
        job,
        {"description": '<p class="x">Same <strong id="y">text</strong></p><!-- c -->'},
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["state"] == state and resp.json()["sentBackToReview"] is False
    assert Event.objects.filter(event_type="jobs.job.updated").count() == before
    assert not JobReview.objects.filter(job_post=job).exists()


@pytest.mark.parametrize("state", ["approved", "published", "paused"])
def test_a_real_change_sends_it_back_once_and_a_repeat_is_a_no_op(company, hr_admin, api, state):
    job = make_job(company, state=state, description="<p>Old</p>")
    client = api(hr_admin)
    body = {"description": "<p>New</p>"}
    first = client.patch(f"{BASE}/{job.pk}", body, format="json")
    assert first.status_code == 200 and first.json()["sentBackToReview"] is True
    assert first.json()["state"] == "in_review"
    # in review the post is locked: the repeat is refused and nothing doubles
    second = client.patch(f"{BASE}/{job.pk}", body, format="json")
    assert second.status_code in (409, 422, 400, 403), second.content
    assert JobReview.objects.filter(job_post=job, action="auto_returned").count() == 1
    assert Event.objects.filter(event_type="jobs.job.updated", subject_id=job.pk).count() == 1


def test_saving_the_same_html_twice_on_a_draft_logs_once(company, hr_admin, api):
    job = make_job(company)
    body = {"requirements": "<ul><li>CA</li></ul>"}
    for _ in range(2):
        assert patch(api, hr_admin, job, body).status_code == 200
    assert Event.objects.filter(event_type="jobs.job.updated", subject_id=job.pk).count() == 1
    assert JobPost.objects.get(pk=job.pk).requirements == "<ul><li>CA</li></ul>"


def test_a_value_already_in_the_database_is_cleaned_again_on_the_way_out(
    company, hr_admin, api
):
    job = make_job(company)
    JobPost.objects.filter(pk=job.pk).update(description="<p>ok</p><script>alert(1)</script>")
    detail = api(hr_admin).get(f"{BASE}/{job.pk}").json()
    assert detail["description"] == "<p>ok</p>"


def test_clone_copies_the_html_as_is(company, hr_admin, api):
    job = make_job(
        company,
        state="published",
        description="<p>A <strong>b</strong></p>",
        responsibilities="<ul><li>x</li></ul>",
        requirements="<h3>R</h3>",
    )
    resp = api(hr_admin).post(f"{BASE}/{job.pk}/clone", {}, format="json")
    assert resp.status_code in (200, 201), resp.content
    copy = JobPost.objects.get(pk=resp.json()["id"])
    assert (copy.description, copy.responsibilities, copy.requirements) == (
        "<p>A <strong>b</strong></p>",
        "<ul><li>x</li></ul>",
        "<h3>R</h3>",
    )


def test_oversized_markup_bombs_are_refused_quickly_and_nothing_is_saved(company, hr_admin, api):
    import time

    job = make_job(company, description="<p>keep</p>")
    for bomb in (
        "<p " * 30_000,
        "<a href='" * 10_000,
        "<!--" * 20_000,
        "<ul>" * 101,
        "<x></p>" * 3_001,  # more tags than the cap (max_tags) allows
        "<b></i>" * 3_001,
    ):
        start = time.perf_counter()
        resp = patch(api, hr_admin, job, {"description": bomb, "title": "Changed"})
        assert time.perf_counter() - start < 3
        body = assert_problem(resp, 400, "VALIDATION_ERROR")
        assert "formatting" in body["fieldErrors"]["description"][0]
    job.refresh_from_db()
    assert (job.title, job.description) == (job.title, "<p>keep</p>") and job.title != "Changed"


@pytest.mark.parametrize(
    "bomb",
    ["<a b='x>' " * 2_900, "<!--x>" * 9_900, "<!---x>" * 8_500, "<p " * 2_900, "<![x>" * 11_000],
)  # fmt: skip
def test_markup_bombs_under_the_size_cap_are_cheap_not_slow_and_never_a_500(
    company, hr_admin, api, bomb
):
    """The stdlib parser spent 91 s on the first of these (the security re-check of C5)."""
    import time

    job = make_job(company)
    start = time.perf_counter()
    resp = patch(api, hr_admin, job, {"description": bomb, "requirements": bomb})
    assert time.perf_counter() - start < 3
    assert resp.status_code == 200, resp.content
    stored = JobPost.objects.get(pk=job.pk)
    assert "<" not in stored.description.replace("<p>", "").replace("</p>", "")


def test_an_unfinished_declaration_is_not_a_server_error(company, hr_admin, api):
    job = make_job(company)
    resp = patch(api, hr_admin, job, {"description": "<p>a</p><![x>", "skills": ["x"]})
    assert resp.status_code == 200, resp.content
    assert resp.json()["description"] == "<p>a</p>"
    detail = api(hr_admin).get(f"{BASE}/{job.pk}")
    assert detail.status_code == 200 and detail.json()["description"] == "<p>a</p>"


def test_over_60000_raw_characters_is_refused_even_if_most_of_it_is_removed(
    company, hr_admin, api
):
    job = make_job(company)
    padded = "<p>a</p>" + "<script>" + "x" * 60_000 + "</script>"
    body = assert_problem(patch(api, hr_admin, job, {"description": padded}), 400, "VALIDATION_ERROR")
    assert body["fieldErrors"]["description"] == [
        "This text has too much formatting; simplify it."
    ]
