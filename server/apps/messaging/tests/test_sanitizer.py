import pytest

from apps.messaging.sanitizer import sanitize_html


def test_script_style_and_handlers_are_removed():
    out = sanitize_html(
        '<p onclick="x()">Hi</p><script>alert(1)</script><style>p{}</style>'
        '<img src=x onerror=alert(1)><iframe src="//e"></iframe><b>bold</b>'
    )
    assert out == "<p>Hi</p>bold"


def test_links_keep_safe_schemes_only():
    assert (
        sanitize_html('<a href="https://x.test/a?b=1&c=2" onclick="x()" style="a">go</a>')
        == '<a href="https://x.test/a?b=1&amp;c=2">go</a>'
    )
    assert sanitize_html('<a href="mailto:a@b.test">m</a>') == '<a href="mailto:a@b.test">m</a>'
    for bad in (
        "javascript:alert(1)",
        " JaVa\tScRiPt:alert(1)",
        "data:text/html;base64,AAAA",
        "vbscript:x",
        "//evil.test",
        "/relative",
    ):
        assert sanitize_html(f'<a href="{bad}">x</a>') == "<a>x</a>", bad


def test_merge_fields_survive_and_may_be_a_whole_link():
    src = '<p>Dear {{ candidate_name }},</p><a href="{{ status_link }}">{{ status_link }}</a>'
    assert sanitize_html(src) == src
    # a merge field glued to other text could build any scheme
    assert sanitize_html('<a href="{{ x }}javascript:1">y</a>') == "<a>y</a>"
    assert sanitize_html('<a href="{% if a %}javascript:1{% endif %}">y</a>') == "<a>y</a>"


def test_template_tags_with_angle_brackets_are_kept_whole():
    src = "{% if a > 1 %}<p>big</p>{% endif %}"
    assert sanitize_html(src) == src


def test_tables_lists_and_unbalanced_markup():
    out = sanitize_html("<table><tr><td colspan='2' style='x'>a</td></tr></table><ul><li>one")
    assert out == '<table><tr><td colspan="2">a</td></tr></table><ul><li>one</li></ul>'


def test_comments_and_declarations_are_dropped():
    assert sanitize_html("a<!-- <script> -->b<!DOCTYPE html><?php x ?>c") == "abc"


def test_text_is_escaped_and_entities_kept():
    assert sanitize_html("1 < 2 & 3 &amp; &lt;b&gt;") == "1 &lt; 2 &amp; 3 &amp; &lt;b&gt;"


@pytest.mark.parametrize(
    "payload",
    [
        "<svg><script>alert(1)</script></svg>",
        "<math><mi xlink:href=javascript:alert(1)>x</mi></math>",
        "<scr<script>ipt>alert(1)</scr</script>ipt>",
        '<a href="jav&#x09;ascript:alert(1)">x</a>',
        '<a href="&#106;avascript:alert(1)">x</a>',
        "<p/onclick=alert(1)>x</p>",
        "<object data=x></object><embed src=x>",
    ],
)
def test_known_xss_vectors_leave_no_executable_markup(payload):
    out = sanitize_html(payload).lower()
    for needle in ("<script", "javascript:", "onclick", "onerror", "<svg", "<object", "<embed"):
        assert needle not in out, (payload, out)


def test_idempotent():
    once = sanitize_html('<p>Hi {{ a }} <a href="https://x.test">l</a><script>x</script></p>')
    assert sanitize_html(once) == once
