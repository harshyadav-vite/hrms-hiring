"""Rich-text job texts on the public careers API (unit U47): the summary is plain text, the three
texts leave sanitised, and search looks at what a visitor reads, not at tag names."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from apps.candidates.selectors import SUMMARY_CHARS, _summary
from apps.candidates.tests.test_public_jobs import detail_url, list_url, live_job, titles
from apps.jobs.models import JobPost

pytestmark = pytest.mark.django_db

VECTORS = json.loads(
    (Path(__file__).parents[3] / "core" / "tests" / "data" / "job_text_xss_vectors.json").read_text(
        encoding="utf-8"
    )
)


def test_summary_is_plain_text_without_tags_or_entities():
    html = "<h3>About</h3><p>We <strong>audit</strong> &amp; advise.</p><ul><li>One</li><li>Two</li></ul>"
    assert _summary(html) == "About We audit & advise. One Two"
    assert "<" not in _summary("<p>" + "word " * 500 + "</p>")
    assert len(_summary("<p>" + "word " * 500 + "</p>")) <= SUMMARY_CHARS
    assert _summary("") == "" and _summary(None) == ""


def test_summary_never_cuts_through_a_tag(company, anon_api):
    live_job(company, slug="long", description="<p><strong>" + "x" * 300 + "</strong></p>")
    row = anon_api.get(list_url(company)).json()["results"][0]
    assert "<" not in row["summary"] and "strong" not in row["summary"]
    assert len(row["summary"]) <= SUMMARY_CHARS


def test_public_detail_returns_sanitised_html(company, anon_api):
    live_job(
        company,
        slug="rich",
        description="<h3>Hi</h3><p>a <strong>b</strong> <em>c</em> <u>d</u></p>",
        responsibilities="<ul><li>x</li></ul><ol><li>y</li></ol>",
        requirements='<p><a href="https://ok.test">l</a><br>m</p>',
    )
    body = anon_api.get(detail_url(company, "rich")).json()
    assert body["description"] == "<h3>Hi</h3><p>a <strong>b</strong> <em>c</em> <u>d</u></p>"
    assert body["responsibilities"] == "<ul><li>x</li></ul><ol><li>y</li></ol>"
    assert body["requirements"] == '<p><a href="https://ok.test">l</a><br>m</p>'
    assert body["summary"] == "Hi a b c d"


# PostgreSQL refuses NUL, so that vector cannot sit in a column in the first place.
STORABLE = [v for v in VECTORS["vectors"] if "\x00" not in v["input"]]


@pytest.mark.parametrize("vector", STORABLE, ids=lambda v: v["name"])
def test_public_payload_is_clean_even_if_the_column_holds_an_xss_vector(company, anon_api, vector):
    """Defence in depth: a value that reached the column by any route (shell, import, old row)
    still leaves the server as sanitised markup."""
    job = live_job(company, slug="v")
    JobPost.objects.filter(pk=job.pk).update(
        description=vector["input"],
        responsibilities=vector["input"],
        requirements=vector["input"],
    )
    resp = anon_api.get(detail_url(company, "v"))
    assert resp.status_code == 200
    body = resp.json()
    for field in ("description", "responsibilities", "requirements", "summary"):
        flat = re.sub(r"[\s\x00-\x20]+", "", body[field]).lower()
        for needle in VECTORS["forbidden"]:
            assert needle not in flat, (vector["name"], field, body[field])
    assert "<" not in body["summary"]
    listing = anon_api.get(list_url(company)).json()["results"][0]
    assert "<" not in listing["summary"]


def test_search_matches_visible_text_not_tag_names(company, anon_api):
    live_job(
        company, title="Alpha", slug="a", description="<p>Statutory <strong>audit</strong></p>"
    )
    live_job(company, title="Beta", slug="b", requirements="<ul><li>Tally experience</li></ul>")
    live_job(company, title="Gamma", slug="c", description="<p>Plain.</p>")
    assert titles(anon_api.get(list_url(company, search="statutory"))) == ["Alpha"]
    assert titles(anon_api.get(list_url(company, search="tally"))) == ["Beta"]
    # words that only exist as markup match nothing
    for word in ("strong", "ul", "li", "p"):
        assert word not in {"statutory", "tally"}
    assert titles(anon_api.get(list_url(company, search="strong"))) == []
    assert titles(anon_api.get(list_url(company, search="href"))) == []


def test_search_finds_ampersands_and_ignores_entity_names(company, anon_api):
    live_job(company, title="Alpha", slug="a", description="<p>Work in R&amp;D and tax</p>")
    live_job(company, title="Beta", slug="b", requirements="<p>1 &lt; 2 and quux&nbsp;zebra</p>")
    assert titles(anon_api.get(list_url(company, search="R%26D"))) == ["Alpha"]
    for entity in ("amp", "lt", "nbsp", "&amp"):
        assert titles(anon_api.get(list_url(company, search=entity.replace("&", "%26")))) == []
    # words are ANDed and also match department/location names (factory counters), so use words
    # no other field can hold
    assert titles(anon_api.get(list_url(company, search="2 quux zebra"))) == ["Beta"]
    assert titles(anon_api.get(list_url(company, search="%3C"))) == ["Beta"]  # a literal "<"
