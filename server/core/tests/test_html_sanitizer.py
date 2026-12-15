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
    assert sanitize_job_text("<ul><li>one<li>two") == "<ul><li>one<li>two</li></li></ul>"
    assert sanitize_job_text("</p></ul>x</li>") == "x"


def test_nesting_depth_is_capped_and_output_stays_balanced():
    out = sanitize_job_text("<ul>" * 500 + "<li>deep</li>" + "</ul>" * 500)
    assert out.count("<ul>") == out.count("</ul>") == JOB_TEXT_POLICY.max_depth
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
    assert sanitize_html(table, policy=EMAIL_POLICY) == "<table><tr><td>x</td></tr></table>uh"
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
