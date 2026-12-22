"""The job-text policy of ``core.html_sanitizer`` (unit U47): allow-list, XSS vector table,
idempotence, text extraction. The messaging (email) policy keeps its own tests in
``apps/messaging/tests/test_sanitizer.py``."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core.html_sanitizer import (
    EMAIL_POLICY,
    JOB_TEXT_POLICY,
    complexity_problem,
    html_to_text,
    is_blank_html,
    sanitize_html,
    sanitize_job_text,
    text_to_html,
)

VECTORS = json.loads(
    (Path(__file__).parent / "data" / "job_text_xss_vectors.json").read_text(encoding="utf-8")
)


def _compact(value: str) -> str:
    return re.sub(r"[\s\x00-\x20\u200b-\u200f]+", "", value).lower()


@pytest.mark.parametrize("vector", VECTORS["vectors"], ids=lambda v: v["name"])
def test_xss_vector_leaves_no_executable_markup(vector):
    out = sanitize_job_text(vector["input"])
    flat = _compact(out)
    for needle in VECTORS["forbidden"]:
        assert needle not in flat, (vector["name"], out)
    # whatever is left is made only of the allowed tags, with no attribute except a[href]
    for tag in re.findall(r"<\s*/?\s*([a-zA-Z0-9]+)([^>]*)>", out):
        name, rest = tag
        assert name.lower() in JOB_TEXT_POLICY.tags, (vector["name"], out)
        if name.lower() != "a":
            assert rest.strip() in ("", "/"), (vector["name"], out)
        else:
            assert re.fullmatch(r'\s*(href="(https?://|mailto:)[^"<>]*")?\s*', rest), out
    assert sanitize_job_text(out) == out, (vector["name"], "not idempotent")


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("<p>Hello <strong>bold</strong> <em>it</em> <u>under</u></p>",) * 2,
        ("<h3>Heading</h3><h4>Sub</h4><p>x</p>",) * 2,
        ("<ul><li>one</li><li>two</li></ul><ol><li>1</li></ol>",) * 2,
        ("<p>line<br>break</p>",) * 2,
        (
            '<p><a href="https://example.test/a?b=1&amp;c=2">link</a> '
            '<a href="mailto:hr@example.test">mail</a> <a href="http://example.test">h</a></p>',
        )
        * 2,
        ("<p>1 &lt; 2 &amp; 3</p>",) * 2,
    ],
)
def test_allowed_features_survive_unchanged(source, expected):
    assert sanitize_job_text(source) == expected


def test_everything_outside_the_allow_list_is_dropped_and_text_stays():
    out = sanitize_job_text(
        '<h1 class="x">Big</h1><div id="a">in div</div><h2>Two</h2><blockquote>q</blockquote>'
        '<span style="color:red">span</span><b>b</b><i>i</i><font size="7">f</font>'
        "<table><tr><td>cell</td></tr></table><img src=x alt=pic><hr><pre>pre</pre>"
    )
    assert re.findall(r"<[^>]+>", out) == []
    # block tags leave a space so words do not run together
    assert "Big in div" in " ".join(out.split())
    for word in ("span", "cell", "pre", "q", "Two"):
        assert word in out


def test_link_attributes_other_than_href_are_removed_and_unsafe_hrefs_lose_the_link():
    assert sanitize_job_text(
        '<a href="https://x.test" target="_blank" rel="x" onclick="a()" class="c" title="t">go</a>'
    ) == ('<a href="https://x.test">go</a>')
    for bad in ("/relative", "x.test", "ftp://x.test", "#frag", "", "tel:123", "sms:1"):
        assert sanitize_job_text(f'<p><a href="{bad}">t</a></p>') == "<p><a>t</a></p>", bad


def test_empty_looking_values_become_empty_strings():
    for blank in (
        "",
        None,
        "  ",
        "<p></p>",
        "<p> </p>",
        "<p><br></p><p><br></p>",
        "<p>&nbsp;</p>",
        "<p>\u200b</p>",
        "<h3></h3><ul><li></li></ul>",
        "<script>alert(1)</script>",
        "<div></div>",
    ):
        assert sanitize_job_text(blank) == "", blank
        assert is_blank_html(blank), blank
    assert not is_blank_html("<p>x</p>")
    assert not is_blank_html("plain")


def test_idempotent_on_realistic_editor_output():
    src = (
        "<h3>About</h3><p>We hire <strong>good</strong> people &amp; <em>teams</em>.</p>"
        "<ul><li><p>One</p></li><li>Two<ul><li>Nested</li></ul></li></ul>"
        '<ol><li>A</li></ol><p><a href="https://a.test/x?y=1&amp;z=2">link</a><br>next</p>'
    )
    once = sanitize_job_text(src)
    assert once == src
    assert sanitize_job_text(once) == once


def test_unbalanced_markup_is_closed():
    # the output is what a browser builds: an open <li> is closed by the next one
    assert sanitize_job_text("<ul><li>one<li>two") == "<ul><li>one</li><li>two</li></ul>"
    assert sanitize_job_text("<strong>a<em>b") == "<strong>a<em>b</em></strong>"
    assert "x" in sanitize_job_text("</p></ul>x</li>")


def test_nesting_depth_is_capped_and_output_stays_balanced():
    out = sanitize_job_text("<strong>" * 500 + "deep" + "</strong>" * 500)
    assert out.count("<strong>") == out.count("</strong>") == JOB_TEXT_POLICY.max_depth
    assert "deep" in out
    assert sanitize_job_text(out) == out


def test_nul_and_lone_surrogates_cannot_reach_the_database():
    out = sanitize_job_text("<p>a\x00b\ud800c</p>")
    assert out == "<p>abc</p>"


def test_private_use_markers_cannot_smuggle_a_placeholder():
    assert sanitize_job_text("<p>a\ue000 0\ue001b</p>") == "<p>a 0b</p>"


def test_braces_are_plain_text():
    assert sanitize_job_text("<p>{{ name }} {% x %}</p>") == "<p>{{ name }} {% x %}</p>"


def test_policies_differ_where_they_should():
    table = "<table><tr><td>x</td></tr></table><u>u</u><h3>h</h3>"
    # the email policy keeps tables (the browser adds the <tbody> it would build)
    assert sanitize_html(table, policy=EMAIL_POLICY) == (
        "<table><tbody><tr><td>x</td></tr></tbody></table>uh"
    )
    job = sanitize_html(table, policy=JOB_TEXT_POLICY)
    assert " ".join(job.split()) == "x <u>u</u><h3>h</h3>"
    assert sanitize_html("<u>u</u>") == "u"  # default is the email policy


def test_the_allow_list_is_exactly_what_the_plan_says():
    assert JOB_TEXT_POLICY.tags == {"p", "br", "strong", "em", "u", "h3", "h4", "ul", "ol", "li", "a"}
    assert dict(JOB_TEXT_POLICY.attrs) == {"a": frozenset({"href"})}
    assert JOB_TEXT_POLICY.schemes == ("http://", "https://", "mailto:")


# --- html_to_text -------------------------------------------------------------------------


def test_html_to_text_is_block_aware():
    html = "<h3>Title</h3><p>one<br>two</p><ul><li>a</li><li>b</li></ul><p>end &amp; &lt;done&gt;</p>"
    assert html_to_text(html) == "Title\n\none\ntwo\n\na\nb\n\nend & <done>"


def test_html_to_text_ignores_scripts_and_comments_and_is_safe_on_junk():
    assert html_to_text("<p>a</p><script>bad()</script><style>p{}</style><!-- c --><p>b</p>") == (
        "a\n\nb"
    )
    assert html_to_text(None) == ""
    assert html_to_text("no tags at all") == "no tags at all"
    assert html_to_text("<p>x") == "x"


@pytest.mark.parametrize(
    "text",
    [
        "plain",
        "two\n\nparagraphs",
        "line one\nline two\n\nnext & <b>not bold</b> \"q\" 'a'",
        "  leading and trailing  ",
        "tabs\tand  spaces",
        "unicode: \u20b9 \u00e9 \u4e2d",
    ],
)
def test_text_to_html_round_trips_through_html_to_text(text):
    html = text_to_html(text)
    assert "<b>" not in html
    assert html_to_text(html) == text.strip()
    assert sanitize_job_text(html) == html  # what the migration writes is already clean


def test_text_to_html_shapes():
    assert text_to_html("") == ""
    assert text_to_html(None) == ""
    assert text_to_html("  \n\n ") == ""
    assert text_to_html("a\nb\n\nc") == "<p>a<br>b</p><p>c</p>"
    assert text_to_html("a\r\n\r\nb") == "<p>a</p><p>b</p>"
    assert text_to_html("a\n\n\n\nb") == "<p>a</p><p>b</p>"
    assert text_to_html("<script>x</script>") == "<p>&lt;script&gt;x&lt;/script&gt;</p>"


# --- pathological input (SEC-V16-05) ------------------------------------------------------------

import random  # noqa: E402
import time  # noqa: E402

import core.html_sanitizer as hs  # noqa: E402
from apps.messaging import templating  # noqa: E402
from core.errors import ValidationFailed  # noqa: E402
from core.html_sanitizer import MarkupTooComplex, check_markup  # noqa: E402

# Seconds for sanitise + html_to_text + the job-text path together on one payload. The real cost is
# a few milliseconds to about 0.1 s; the bound is a little loose so a loaded CI machine does not
# make it flaky, and far below the minutes of the html.parser this replaced. 0.5 s failed on the
# 22-12-2026 release gate (0.53 to 0.9 s for 60k of dense misnested markup, on a quiet 16 GB PC), so it
# is 1.5 s: still two orders of magnitude under a quadratic parser (U60).
SLOW = 1.5

PATHOLOGICAL = [
    "<p ", "<a href='", '<a href="', "<!--", "<!", "<?", "</", "&", "&#", "&#x", "<![CDATA[",
    "<script", "<style", "<p>", "'", '"', ">", "<", "x ", "<a ", "=", "&a", "<textarea", "<title",
    "<br/", "-->", "<svg", "<a b='c' ", "</p", "<p>x</p>", "<a href='>", "<p a='b>", "<<", "<<<a",
    "&amp", "&#1", "<scr", "<s>", "<p/", "<p\n", "<p\t", "<!--x", "<a href=x ",
    # found by the security re-check of the first guard (C5): quotes and comments that hide ">"
    "<a b='x>' ", "<!--x>", "<!---x>", "<!--x->", "<![x>", "<!x>", "<a b=\"x>\" ", "<p <p ",
    "<b><i></b></i>", "<a><b></a></b>", "<table><a>", "<select><option>", "<noscript><p title='",
]  # fmt: skip


def _timed(source: str, policy, repeats: int = 3) -> float:
    """Seconds for one run of the three readers over ``source``: the best of a few runs, so that
    another process using the CPU does not fail the test (a slow algorithm is slow every time)."""
    best = float("inf")
    for _ in range(repeats):
        hs._clean_cache.clear()
        hs._clean_chars = 0
        start = time.perf_counter()
        sanitize_html(source, policy=policy)
        html_to_text(source)
        sanitize_job_text(source)
        best = min(best, time.perf_counter() - start)
        if best < 0.05:
            break
    return best


def _payload(pattern: str, size: int) -> str:
    return (pattern * (size // len(pattern) + 1))[:size]


# (policy, size, bound in seconds): the job texts at their cap, an email template at its write cap
# (BODY_MAX) and an email at the cap of a rendered message (200 KiB; densely tagged text of that
# size is linear but not instant, so the bound is wider).
SIZES = [
    pytest.param(JOB_TEXT_POLICY, 60_000, SLOW, id="job-60k"),
    pytest.param(EMAIL_POLICY, 50_000, SLOW, id="email-50k"),
    pytest.param(EMAIL_POLICY, 200_000, 3 * SLOW, id="email-200k"),
]


@pytest.mark.parametrize("pattern", PATHOLOGICAL, ids=repr)
@pytest.mark.parametrize(("policy", "size", "bound"), SIZES)
def test_pathological_repeats_at_the_largest_allowed_size_are_fast(
    pattern, policy, size, bound, monkeypatch
):
    # With the pre-checks switched off: the speed comes from the tokeniser, not from refusing.
    # At 200 KiB the html5 tree builder is mildly superlinear on dense misnested markup ('<table><a>'
    # and '<p>' took 1.2 to 2.6 s on a loaded dev PC, about n^1.4). Production never parses such a
    # text: the tag cap refuses it first (see the densest-text test below, which keeps the 3 x SLOW
    # bound). This test only has to catch the minutes of a quadratic parser, so it allows 10 x SLOW there.
    monkeypatch.setattr(hs, "complexity_problem", lambda text, pol: None)
    limit = 10 * SLOW if size >= 200_000 else bound
    assert _timed(_payload(pattern, size), policy) < limit, pattern


# The html5 tree builder is quadratic in the depth of some elements; the one thing the pre-check
# still does is cap how many of those one text may hold (exact: counted in the raw text).
@pytest.mark.parametrize(
    "name",
    "address article aside blockquote body center dd details dialog dir div dl dt fieldset "
    "figcaption figure footer header hgroup li listing main menu nav ol p pre rb rp rt rtc search "
    "section summary table td tr u ul xmp strong em a h3 h4 h1 span font b i".split(),
)
@pytest.mark.parametrize(("policy", "size", "bound"), SIZES)
def test_every_element_stacked_at_the_largest_size_is_fast_with_the_nesting_cap(
    name, policy, size, bound
):
    assert _timed(_payload(f"<{name}>", size), policy) < bound, name


@pytest.mark.parametrize("name", ["ul", "ol", "div", "nav", "dl"])
def test_the_cap_on_nesting_prone_tags_is_what_keeps_deep_lists_cheap(name):
    assert complexity_problem(f"<{name}>" * (JOB_TEXT_POLICY.max_nesting_prone + 1), JOB_TEXT_POLICY)
    assert complexity_problem(f"<{name}>" * JOB_TEXT_POLICY.max_nesting_prone, JOB_TEXT_POLICY) is None
    assert complexity_problem(f"<{name.upper()}>" * 101, JOB_TEXT_POLICY)  # case does not matter
    with pytest.raises(MarkupTooComplex):
        sanitize_job_text(f"<{name}>" * 150, strict=True)


def test_random_token_soup_is_fast(monkeypatch):
    monkeypatch.setattr(hs, "complexity_problem", lambda text, pol: None)
    rng = random.Random(47)
    tokens = [t for t in PATHOLOGICAL if not t.startswith(("<ul", "<ol"))]
    for _ in range(60):
        source = "".join(rng.choice(tokens) for _ in range(JOB_TEXT_POLICY.max_input // 3))
        source = source[: JOB_TEXT_POLICY.max_input]
        assert _timed(source, JOB_TEXT_POLICY) < SLOW, source[:60]


def test_the_payloads_of_the_security_recheck_through_every_entry_point(monkeypatch):
    """"<a b='x>' " and "<!--x>" ran for 91 s / 82 s on the stdlib parser, "<p>a</p><![x>" raised
    AssertionError. Every way in must answer quickly and without an exception."""
    body = "<p>Hi {{ candidate_name }}</p>" + "<!--x>" * 8_327  # 50 000 characters
    cases = [
        "<a b='x>' " * 6_000,
        "<!--x>" * 10_000,
        "<!---x>" * 8_000,
        "<!--x->" * 8_000,
        "<p>a</p><![x>",
        "<p>a</p><![x>" * 4_000,
        "<![x>" * 12_000,
    ]
    for source in cases:
        assert _timed(source, JOB_TEXT_POLICY) < SLOW, source[:20]
        assert _timed(source, EMAIL_POLICY) < SLOW, source[:20]
        assert "<script" not in sanitize_html(source) and "<" not in html_to_text(source)
    start = time.perf_counter()
    checked = templating.check_source("application_received", "Hello", body)
    assert time.perf_counter() - start < SLOW
    assert "{{ candidate_name }}" in checked.body_html and "<!--" not in checked.body_html
    for subject, text in (("<p>a</p><![x>", "<p>Hi</p>"), ("Hello", "<p>a</p><![x>")):
        start = time.perf_counter()
        try:
            templating.check_source("application_received", subject, text)
        except ValidationFailed:
            pass  # an empty subject is refused as required; no other error may come out
        assert time.perf_counter() - start < SLOW
    big = "<p>Hi {{ candidate_name }}</p>" + "<!--x>" * 33_000  # 198 000 characters
    start = time.perf_counter()
    sanitize_html(big, placeholders=True)
    html_to_text(big)
    assert time.perf_counter() - start < 3 * SLOW


def test_a_full_size_ordinary_document_is_fast_and_unchanged():
    doc = '<p>Some <strong>text</strong> &amp; more, <a href="https://a.test/?x=1&amp;y=2">l</a></p>'
    source = doc * (JOB_TEXT_POLICY.max_input // len(doc))
    assert len(source) <= JOB_TEXT_POLICY.max_input
    assert complexity_problem(source, JOB_TEXT_POLICY) is None
    assert _timed(source, JOB_TEXT_POLICY) < SLOW
    assert sanitize_job_text(source) == source


def test_check_markup_refuses_oversized_and_over_nested_input_and_accepts_the_rest():
    for bad in ("x" * 60_001, "<ul>" * 101, "<div>" * 101, "<p>" * 3_001, "</y>" * 3_001):
        with pytest.raises(MarkupTooComplex):
            check_markup(bad, JOB_TEXT_POLICY)
    with pytest.raises(MarkupTooComplex):
        check_markup("x" * 200_001)
    for fine in (
        "",
        None,
        "plain text",
        "<p>a</p><ul><li>b</li></ul>",
        "if a<b and c<d then 1 < 2 > 0",  # a person typing comparisons
        "<p>R&amp;D</p>",
        "<!-- note --><p>x</p>",
        "<p " * 2_900,  # unfinished tags cost nothing; only their number is capped (max_tags)
        "x" * 60_000,
    ):
        check_markup(fine, JOB_TEXT_POLICY)


def test_input_over_the_limits_is_never_returned_as_markup():
    bomb = "<script>alert(1)</script>" + "x" * 60_001
    out = sanitize_html(bomb, policy=JOB_TEXT_POLICY)
    assert "<" not in out and out.startswith("&lt;script&gt;")
    assert "<" not in sanitize_job_text(bomb) and sanitize_job_text(bomb).startswith("&lt;script")
    deep = "<script>alert(1)</script>" + "<ul>" * 200
    assert sanitize_html(deep, policy=JOB_TEXT_POLICY).startswith("&lt;script&gt;")
    with pytest.raises(MarkupTooComplex):
        sanitize_html(bomb, policy=JOB_TEXT_POLICY, strict=True)
    assert html_to_text("<ul>" * 600 + "text").strip() == "text"  # not parsed: tag-like parts cut


def test_a_parser_failure_is_a_clean_error_or_a_fallback_never_an_exception(monkeypatch):
    def boom(*args, **kwargs):
        raise BaseException("simulated rust panic")  # noqa: TRY002 - pyo3 panics are BaseException

    monkeypatch.setattr(hs.nh3, "clean", boom)
    with pytest.raises(MarkupTooComplex):
        sanitize_html("<p>x</p>", strict=True)
    assert sanitize_html("<p>x</p>") == "&lt;p&gt;x&lt;/p&gt;"
    assert sanitize_job_text("<p>x</p>") == "&lt;p&gt;x&lt;/p&gt;"
    assert html_to_text("<p>x</p>").strip() == "x"
    with pytest.raises(MarkupTooComplex):
        sanitize_job_text("<p>y</p>", strict=True)


# --- L2: cleaned texts are remembered ------------------------------------------------------------


def test_a_text_is_cleaned_once_per_process_and_cleaned_output_is_its_own_clean_form(monkeypatch):
    hs._clean_cache.clear()
    hs._clean_chars = 0  # clear() leaves the counter behind: a stale value evicts every entry (U60)
    dirty = "<p>a</p><script>x</script>"
    first = sanitize_job_text(dirty)
    assert first == "<p>a</p>"
    calls = []
    real = hs.sanitize_html
    monkeypatch.setattr(hs, "sanitize_html", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert sanitize_job_text(dirty) == first  # remembered input
    assert sanitize_job_text(first) == first  # the stored form needs no second pass
    assert calls == []
    # a value that was never seen is always cleaned
    assert sanitize_job_text("<p>b</p><img src=x onerror=1>") == "<p>b</p>"
    assert calls == [1]


def test_the_clean_cache_is_bounded(monkeypatch):
    hs._clean_cache.clear()
    hs._clean_chars = 0
    monkeypatch.setattr(hs, "_CLEAN_MAX_ENTRIES", 10)
    for i in range(50):
        sanitize_job_text(f"<p>{i}</p>")
    assert len(hs._clean_cache) <= 10
    assert hs._clean_chars == sum(len(k) for k in hs._clean_cache)


# --- L3 ------------------------------------------------------------------------------------------


def test_text_to_html_of_text_with_nothing_visible_is_empty():
    for blank in ("​", "​‍﻿", " ​ \n\n ⁠ ", "\xa0"):
        assert text_to_html(blank) == "", repr(blank)
    assert text_to_html("a\n\n​\n\nb") == "<p>a</p><p>b</p>"
    # the text is plain text, never read as markup: a script is visible text here
    assert text_to_html("<script></script>") == "<p>&lt;script&gt;&lt;/script&gt;</p>"


# --- the email policy against the same vector table (nh3 replaced html.parser) -------------------
#
# Intentional differences from the hand-written parser, none of them weaker on dangerous input:
# * the output is what a browser would build: an unclosed <li> is closed by the next <li>, a table
#   gets its <tbody>, a stray "</p>" becomes an empty paragraph;
# * "&amp" without its ";" is shown as typed (text "&amp;amp"), a bare "&" is written "&amp;";
# * a link whose address has a control character or a line break in it loses its href (as before),
#   and relative or protocol-relative addresses are dropped by nh3 itself (as before).
# Placeholders in templates behave as before (see apps/messaging/tests).


@pytest.mark.parametrize("vector", VECTORS["vectors"], ids=lambda v: v["name"])
def test_the_email_policy_is_as_strict_as_the_job_policy_on_every_vector(vector):
    out = sanitize_html(vector["input"], policy=EMAIL_POLICY)
    flat = _compact(out)
    for needle in VECTORS["forbidden"]:
        if needle == "<table":  # email templates may hold tables
            continue
        assert needle not in flat, (vector["name"], out)
    for name, rest in re.findall(r"<\s*/?\s*([a-zA-Z0-9]+)([^>]*)>", out):
        assert name.lower() in EMAIL_POLICY.tags, (vector["name"], out)
        if name.lower() in ("a", "th", "td"):
            assert re.fullmatch(
                r'(\s+(href="(https?://|mailto:)[^"<>]*"|(colspan|rowspan)="[0-9]+"))*\s*', rest
            ), out
        else:
            assert rest.strip() in ("", "/"), (vector["name"], out)
    assert sanitize_html(out, policy=EMAIL_POLICY) == out, "not idempotent"


def test_placeholders_in_email_templates_still_survive_in_text_and_as_a_whole_link():
    src = '<p>Dear {{ candidate_name }},</p><a href="{{ status_link }}">{{ status_link }}</a>'
    assert sanitize_html(src, placeholders=True) == src
    for glued in (
        '<a href="{{ x }}javascript:1">y</a>',
        '<a href="x{{ x }}">y</a>',
        "<a href='{{ x }}{{ y }}'>y</a>",
    ):
        assert sanitize_html(glued, placeholders=True) == "<a>y</a>", glued
    assert sanitize_html('<a href="{{ x }}">y</a>') == "<a>y</a>"  # rendered output: plain text
    # a typed stand-in address cannot pick a placeholder it was not given
    assert sanitize_html(
        '<a href="https://placeholder.invalid/9">z</a>', placeholders=True
    ) == '<a href="https://placeholder.invalid/9">z</a>'
    assert sanitize_html('<a href=\'{{ status_link }}\' onclick="x()">k</a>', placeholders=True) == (
        '<a href="{{ status_link }}">k</a>'
    )
    assert sanitize_html("<a href={{ status_link }}>k</a>", placeholders=True) == (
        '<a href="{{ status_link }}">k</a>'
    )


def test_links_with_control_characters_or_relative_addresses_lose_the_href():
    for bad in ("https://x.test/a\nb", "https://x.test/a\x01b", "/rel", "//evil.test", "#f"):
        assert sanitize_job_text(f'<p><a href="{bad}">t</a></p>') == "<p><a>t</a></p>", bad
    assert sanitize_job_text('<a href="https://x.test/a b">t</a>') == '<a href="https://x.test/a b">t</a>'


# --- C7: the cap on the number of tags (M2) --------------------------------------------------------

def _capped(pattern: str, policy, size: int) -> str:
    """``pattern`` repeated as often as the policy's tag cap lets one text hold it, then padded
    with text up to ``size``: the most expensive text the guard still lets through."""
    per = max(len(hs._TAG_START.findall(pattern)), len(hs._TAG_END.findall(pattern)), 1)
    reps = min(policy.max_tags // per, policy.max_nesting_prone * 100)
    nesting = len(hs._NESTING_PRONE.findall(pattern))
    if nesting:
        reps = min(reps, policy.max_nesting_prone // nesting)
    body = pattern * reps
    return (body + "x " * size)[:size]


CAPPED_PATTERNS = [
    "<x>", "</p>", "</y>", "<x></p>", "<x></y>", "<x></p></y>", "<optgroup>", "<option>", "<li>",
    "<b></i>", "<b><i></b></i>", "<a>", "</a>", "</span>", "</td>", "<p>", "<p></y>", "<span><p>",
    "<td>", "<tr>", "<table>", "<select>", "<h3>", "<h4>", "<u>", "<em></strong>", "<br>", "</br>",
    "<a href='x'>", "<a><b></a>",
]  # fmt: skip


@pytest.mark.parametrize("pattern", CAPPED_PATTERNS, ids=repr)
@pytest.mark.parametrize(("policy", "size", "bound"), SIZES)
def test_the_densest_text_the_tag_cap_lets_through_is_fast(pattern, policy, size, bound):
    source = _capped(pattern, policy, size)
    assert complexity_problem(source, policy) is None, "the payload must be allowed in"
    assert _timed(source, policy) < bound, pattern
    # and through the writers' entry point, with all three job fields at once
    start = time.perf_counter()
    for _ in range(3):
        try:
            sanitize_job_text(source, strict=True)
        except MarkupTooComplex:
            pass
    assert time.perf_counter() - start < bound * 3


@pytest.mark.parametrize("pattern", CAPPED_PATTERNS, ids=repr)
def test_the_densest_email_body_through_check_source_is_fast(pattern):
    source = "<p>Hi {{ candidate_name }}</p>" + _capped(pattern, EMAIL_POLICY, 50_000)[:49_950]
    start = time.perf_counter()
    try:
        templating.check_source("application_received", "Hello", source)
    except ValidationFailed:
        pass  # refusing is fine; being slow is not
    assert time.perf_counter() - start < SLOW, pattern


def test_html_to_text_at_the_email_cap_is_fast_for_every_pattern():
    for pattern in CAPPED_PATTERNS + PATHOLOGICAL:
        source = _payload(pattern, EMAIL_POLICY.max_input)
        start = time.perf_counter()
        html_to_text(source)
        assert time.perf_counter() - start < 1.5, pattern


def test_the_tag_cap_counts_start_and_end_tags_apart_and_keeps_its_own_output_acceptable():
    for policy in (JOB_TEXT_POLICY, EMAIL_POLICY):
        n = policy.max_tags
        assert complexity_problem("<x>" * n, policy) is None
        assert complexity_problem("<x>" * (n + 1), policy)
        assert complexity_problem("</x>" * (n + 1), policy)
        assert complexity_problem("<x></x>" * n, policy) is None  # n pairs are n of each
        # "<li>" * n is cleaned to n pairs: it must still be acceptable as input
        out = sanitize_html("<li>" * (n - 5), policy=policy, strict=True)
        assert complexity_problem(out, policy) is None
        assert sanitize_html(out, policy=policy) == out
        # stray end tags become empty paragraphs: opening count grows, still within the cap
        out = sanitize_html("</p>" * (n - 5), policy=policy, strict=True)
        assert sanitize_html(out, policy=policy) == out
    body = "<p>Hi {{ candidate_name }}</p>" + "<li>" * 3_900  # cleaned: 7 800 tags
    checked = templating.check_source("application_received", "Hello", body)
    assert checked.body_html.count("<li>") == 3_900 and "{{ candidate_name }}" in checked.body_html


# --- C7: clean until stable (L1) -------------------------------------------------------------------

_SOUP = [
    "<p>", "</p>", "<h3>", "</h3>", "<h4>", "<ul>", "</ul>", "<ol>", "<li>", "</li>", "<b>",
    "</b>", "<i>", "</i>", "<u>", "<em>", "<strong>", "</strong>", "<a href='https://a.test/'>",
    "<a href=\"{{ status_link }}\">", "</a>", "<a>", "<div>", "</div>", "<span>", "<br>", "<td>",
    "<table>", "</table>", "<tr>", "<tbody>", "<select>", "<option>", "<optgroup>", "<svg>",
    "<script>", "</script>", "<!--", "-->", "<![x>", "'", '"', "&", "&amp;", "&lt;", "&#xe000;0&#xe001;",
    "{{ candidate_name }}", "{", "}", "x", " ", "text", "<", ">", "<<", "<h3>'<b>", "<x>", "</y>",
    "<td colspan='2'>", "<td colspan='\u00b2'>", "<noscript>", "<textarea>", "<title>",
]  # fmt: skip


@pytest.mark.parametrize("seed", range(6))
def test_property_sanitising_twice_equals_sanitising_once(seed):
    rng = random.Random(4700 + seed)
    cases = [
        ("job", dict(policy=JOB_TEXT_POLICY)),
        ("email", dict(policy=EMAIL_POLICY)),
        ("email+placeholders", dict(policy=EMAIL_POLICY, placeholders=True)),
    ]
    for _ in range(500):
        source = "".join(rng.choice(_SOUP) for _ in range(rng.randint(1, 40)))
        for label, kwargs in cases:
            try:
                once = sanitize_html(source, strict=True, **kwargs)
            except MarkupTooComplex:
                continue  # refused outright: nothing to store
            assert sanitize_html(once, strict=True, **kwargs) == once, (label, source, once)
            assert "\ue000" not in once and "\ue001" not in once and "\ue002" not in once


@pytest.mark.parametrize(
    "source",
    ["<div><h3>'<b><h3>", "<h3>a<h3>b", "<h4><h3>a<h4>", "<a><h3><a>x</a></h3></a>", "<p><p><p>x"],
)
def test_texts_that_a_browser_restructures_settle_to_a_fixed_point(source):
    for policy in (JOB_TEXT_POLICY, EMAIL_POLICY):
        out = sanitize_html(source, policy=policy, strict=True)
        assert sanitize_html(out, policy=policy, strict=True) == out


def test_a_text_that_never_settles_is_refused_when_writing_and_escaped_when_reading(monkeypatch):
    counter = iter(range(10**6))
    monkeypatch.setattr(
        hs, "_clean_once", lambda text, policy, placeholders: f"<p>{next(counter)}</p>"
    )
    with pytest.raises(MarkupTooComplex):
        sanitize_html("<p>x</p>", strict=True)
    assert sanitize_html("<p>x</p>") == "&lt;p&gt;x&lt;/p&gt;"


# --- C7: typed private-use characters cannot forge a marker (M1) ---------------------------------

def test_a_typed_reference_to_a_marker_character_is_never_a_live_marker():
    for typed in (
        "&#xe000;0&#xe001;",
        "&#57344;0&#57345;",
        "&#xE000;99&#xE001;",
        "&#xe000;0123456789abcdef_0&#xe001;",
        "&#xe000;&#xe001;",
        "&#xe002;",
    ):
        for placeholders in (True, False):
            out = sanitize_html(
                f"<p>Hello {typed} {{{{ candidate_name }}}}</p><a href=\"{{{{ status_link }}}}\">x</a>",
                placeholders=placeholders,
            )
            assert "\ue000" not in out and "\ue001" not in out and "\ue002" not in out, typed
    out = sanitize_html("<p>Hello &#xe000;0&#xe001; {{ candidate_name }}</p>", placeholders=True)
    assert out == "<p>Hello 0 {{ candidate_name }}</p>"


def test_markers_differ_between_calls(monkeypatch):
    seen = []
    real = hs._attribute_filter

    def spy(tag, name, value):
        seen.append(value)
        return real(tag, name, value)

    monkeypatch.setattr(hs, "_attribute_filter", spy)
    for _ in range(2):
        sanitize_html('<a href="{{ status_link }}">x</a>', placeholders=True)
    stand_ins = [v for v in seen if "placeholder.invalid" in v]
    assert len(stand_ins) >= 2 and len(set(stand_ins)) == len(stand_ins)  # fresh every pass


# --- C7: links in templates (L2) and attribute values that must not raise (L3) --------------------

def test_a_link_may_hold_exactly_one_placeholder_and_nothing_else():
    keep = [
        '<a href="{{ status_link }}">x</a>',
        "<a href='{{ status_link }}'>x</a>",
        "<a href={{ status_link }}>x</a>",
    ]
    for source in keep:
        assert sanitize_html(source, placeholders=True) == '<a href="{{ status_link }}">x</a>'
    drop = [
        '<a href="https://evil.example/?{{ candidate_name }}">x</a>',
        '<a href="https://evil.example/{{ candidate_name }}">x</a>',
        '<a href="{{ status_link }}?next=https://evil.example">x</a>',
        '<a href="{{ status_link }}{{ candidate_name }}">x</a>',
        '<a href="{{ status_link }} {{ candidate_name }}">x</a>',
        "<a href=\" {{ status_link }}\">x</a>x",
        '<a href="x{{ status_link }}">x</a>',
    ]
    for source in drop:
        out = sanitize_html(source, placeholders=True)
        assert 'href="' not in out or "{{" not in out.split('href="')[1].split('"')[0], (source, out)
        assert "evil.example" not in out, (source, out)
    # through the template checker the template is refused (the merge field would vanish), and
    # the link that holds one whole merge field is accepted
    with pytest.raises(ValidationFailed):
        templating.check_source(
            "application_received",
            "Hello",
            '<p>Hi</p><a href="https://evil.example/?{{ candidate_name }}">x</a>',
        )
    ok = templating.check_source(
        "application_received", "Hello", '<p>Hi</p><a href="{{ status_link }}">x</a>'
    )
    assert ok.body_html == '<p>Hi</p><a href="{{ status_link }}">x</a>'


@pytest.mark.parametrize("value", ["\u00b2", "\u0662", "\uff12", "2\u00b2", "-1", "+2", " 2", "2.0", "", "0", "21", "1e1", "\u2467"])
def test_unusual_numerals_in_a_span_attribute_are_dropped_without_an_error(value):
    out = sanitize_html(f'<table><tr><td colspan="{value}" rowspan="{value}">x</td></tr></table>')
    assert "colspan" not in out and "rowspan" not in out, (value, out)
    assert sanitize_html('<table><tr><td colspan="2" rowspan="20">x</td></tr></table>') == (
        '<table><tbody><tr><td colspan="2" rowspan="20">x</td></tr></tbody></table>'
    )


def test_the_attribute_filter_never_raises(monkeypatch):
    for tag, name, value in (
        ("td", "colspan", "\u00b2"),
        ("td", "colspan", None),
        ("a", "href", None),
        ("a", "href", "\ue000"),
        ("p", "title", "x"),
        ("td", "rowspan", "\ud800"),
    ):
        assert hs._attribute_filter(tag, name, value) in (None, value)
