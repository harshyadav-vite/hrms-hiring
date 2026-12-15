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


def test_placeholders_survive_when_a_template_is_saved_and_may_be_a_whole_link():
    src = '<p>Dear {{ candidate_name }},</p><a href="{{ status_link }}">{{ status_link }}</a>'
    assert sanitize_html(src, placeholders=True) == src
    # a placeholder glued to other text could build any scheme
    assert sanitize_html('<a href="{{ x }}javascript:1">y</a>', placeholders=True) == "<a>y</a>"
    assert sanitize_html('<a href="{{ x }}">y</a>') == "<a>y</a>"  # rendered output: plain text


def test_braces_are_plain_text_outside_template_mode_and_never_special():
    src = "{{ candidate_name }} {% debug %} {# x #} <b>x</b>"
    out = sanitize_html(src)
    assert out == "{{ candidate_name }} {% debug %} {# x #} x"
    assert sanitize_html('{{ "{{<img src=x onerror=alert(1)>}" }}') == '{{ "{{}" }}'


def test_tables_lists_and_unbalanced_markup():
    out = sanitize_html("<table><tr><td colspan='2' style='x'>a</td></tr></table><ul><li>one")
    # a browser builds the <tbody> and closes the list; the old hand-written parser did neither
    assert out == (
        '<table><tbody><tr><td colspan="2">a</td></tr></tbody></table><ul><li>one</li></ul>'
    )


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


def test_templates_full_of_unfinished_tags_are_cheap_and_never_an_unexpected_error():
    import time

    from apps.messaging import templating
    from core.errors import ValidationFailed

    for subject, body in (("Hello", "<p " * 16_000), ("<a href='" * 5_000, "<p>x</p>")):
        start = time.perf_counter()
        with pytest.raises(ValidationFailed):  # the unfinished tag swallows everything: "required"
            templating.check_source("application_received", subject, body)
        assert time.perf_counter() - start < 1
    assert templating.check_source(
        "application_received", "Hello", "<p>Dear {{ candidate_name }},</p><![x>"
    ).body_html == "<p>Dear {{ candidate_name }},</p>"
    # a body over the size limit is refused with a sentence
    with pytest.raises(ValidationFailed) as caught:
        templating.check_source("application_received", "Hello", "<p>x</p>" * 40_000)
    assert "too much formatting" in str(caught.value.field_errors)
    # ordinary templates are untouched
    templating.check_source("application_received", "Hello", "<p>Dear {{ candidate_name }}</p>")


def test_the_email_sanitiser_gives_back_text_not_markup_for_input_it_will_not_parse():
    out = sanitize_html("<script>x</script>" + "y" * 200_001)
    assert "<" not in out


# --- C7 (M1): a typed reference to a marker character is just text ------------------------------

_TYPED_MARKERS = [
    "&#xe000;0&#xe001;",
    "&#57344;0&#57345;",
    "&#xe000;7&#xe001;",
    "&#xe000;0123456789abcdef_0&#xe001;",
    "&#xe002;",
]


@pytest.mark.parametrize("typed", _TYPED_MARKERS)
def test_a_typed_marker_reference_is_not_an_error_and_not_a_placeholder(typed):
    from apps.messaging import templating
    from apps.messaging.merge_fields import sample_context

    source = f'<p>Hello {typed} {{{{ candidate_name }}}}</p><a href="{{{{ status_link }}}}">x</a>'
    checked = templating.check_source("application_received", "Subj", source)  # no IndexError
    assert checked.body_html.count("{{ candidate_name }}") == 1
    assert checked.body_html.count('href="{{ status_link }}"') == 1
    for ch in ("", "", ""):
        assert ch not in checked.body_html
    # the template is stored as it was checked; preview and delivery fill it in the same way
    subject, rendered = templating.render_preview(
        "application_received",
        checked.subject,
        checked.body_html,
        sample_context("application_received", company_name="Acme"),
    )
    assert "{{" not in rendered and "" not in rendered and "" not in rendered
    assert "placeholder.invalid" not in rendered


def test_the_repro_of_the_review_does_not_raise():
    from apps.messaging import templating

    templating.check_source("application_received", "Subj", "<p>Hello &#xe000;0&#xe001;</p>")


def test_typed_markers_cannot_pick_a_placeholder_that_was_not_typed():
    from apps.messaging import templating

    # no placeholder in the template: none may appear after cleaning, whatever index is typed
    for typed in ("&#xe000;0&#xe001;", "&#xe000;0123456789abcdef_0&#xe001;"):
        checked = templating.check_source("application_received", "Subj", f"<p>a {typed} b</p>")
        assert "{{" not in checked.body_html
