"""Data migration ``jobs/0005_rich_text_descriptions`` (unit U47): plain text becomes escaped
paragraphs, runs twice without change, reverses to text, leaves everything else alone."""

from __future__ import annotations

import importlib

import pytest
from django.apps import apps as django_apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.jobs.factories import JobPostFactory
from apps.jobs.models import JobPost
from core.html_sanitizer import html_to_text

migration = importlib.import_module("apps.jobs.migrations.0005_rich_text_descriptions")

pytestmark = pytest.mark.django_db

FIELDS = ("description", "responsibilities", "requirements")


def run_forward():
    return migration.to_html(django_apps, None)


def run_back():
    return migration.to_text(django_apps, None)


def raw(job):
    return {f: JobPost.objects.values_list(f, flat=True).get(pk=job.pk) for f in FIELDS}


def test_plain_text_becomes_escaped_paragraphs(company):
    job = JobPostFactory(
        company=company,
        description="Lead audits.\nReport to the partner.\n\nTravel <10% & more\r\n\r\n\r\nEnd",
        responsibilities="One line",
        requirements="",
    )
    assert run_forward() == 1
    assert raw(job) == {
        "description": (
            "<p>Lead audits.<br>Report to the partner.</p><p>Travel &lt;10% &amp; more</p><p>End</p>"
        ),
        "responsibilities": "<p>One line</p>",
        "requirements": "",
    }


def test_markup_typed_into_old_plain_text_is_escaped_not_kept(company):
    job = JobPostFactory(
        company=company,
        description='<script>alert(1)</script><img src=x onerror=alert(1)> <b>bold</b>',
    )
    run_forward()
    value = raw(job)["description"]
    assert value.startswith("<p>&lt;script&gt;") and "<script" not in value and "<img" not in value
    assert html_to_text(value) == '<script>alert(1)</script><img src=x onerror=alert(1)> <b>bold</b>'


def test_runs_twice_without_a_second_change(company):
    JobPostFactory(company=company, description="a\n\nb", responsibilities="x & y")
    JobPostFactory(company=company, description="<p>Already <strong>rich</strong></p>")
    assert run_forward() == 1  # the second post is already HTML
    first = {j.pk: raw(j) for j in JobPost.objects.all()}
    assert run_forward() == 0
    assert {j.pk: raw(j) for j in JobPost.objects.all()} == first


def test_html_that_was_already_there_is_cleaned_not_trusted(company):
    job = JobPostFactory(company=company, description="<p>ok</p><script>alert(1)</script>")
    run_forward()
    assert raw(job)["description"] == "<p>ok</p>"


def test_updated_at_and_other_columns_do_not_move(company):
    job = JobPostFactory(company=company, title="Keep", description="plain")
    before = JobPost.objects.get(pk=job.pk)
    run_forward()
    after = JobPost.objects.get(pk=job.pk)
    assert after.updated_at == before.updated_at
    assert (after.title, after.state, after.skills) == (before.title, before.state, before.skills)
    assert after.description == "<p>plain</p>"


def test_more_rows_than_one_batch_are_all_converted(company, monkeypatch):
    monkeypatch.setattr(migration, "BATCH", 3)
    jobs = [JobPostFactory(company=company, description=f"text {i}") for i in range(8)]
    assert run_forward() == 8
    assert {raw(j)["description"] for j in jobs} == {f"<p>text {i}</p>" for i in range(8)}


def test_reverse_gives_the_text_back(company):
    text = "Lead audits.\nReport to the partner.\n\nTravel <10% & more\n\nEnd"
    job = JobPostFactory(company=company, description=text, requirements="  ")
    run_forward()
    assert run_back() == 1
    assert raw(job)["description"] == text
    assert run_back() == 0  # reverse twice: nothing more to do


def test_reverse_flattens_rich_text_from_the_editor(company):
    job = JobPostFactory(
        company=company,
        description="<h3>Role</h3><p>A <strong>b</strong><br>c</p><ul><li>x</li><li>y</li></ul>",
    )
    run_back()
    assert raw(job)["description"] == "Role\n\nA b\nc\n\nx\ny"


@pytest.mark.django_db(transaction=True)
def test_applies_and_unapplies_through_the_migration_executor(company):
    job = JobPostFactory(company=company, description="one\n\ntwo")
    executor = MigrationExecutor(connection)
    executor.migrate([("jobs", "0004_requisition_optional")])
    assert raw(job)["description"] == "one\n\ntwo"
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())
    assert raw(job)["description"] == "<p>one</p><p>two</p>"


@pytest.mark.parametrize(
    "editor_html",
    [
        "<ul><li>One</li><li>Two</li></ul>",
        "<ol><li>One</li></ol><p>after</p>",
        "<h3>Heading</h3><p>text</p>",
        "<h4>Sub</h4>",
        "<p>Para</p>",
    ],
)
def test_editor_html_that_does_not_start_with_a_paragraph_is_left_alone(company, editor_html):
    job = JobPostFactory(company=company, description=editor_html, requirements=editor_html)
    assert run_forward() == 0
    assert run_forward() == 0
    assert raw(job)["description"] == editor_html and raw(job)["requirements"] == editor_html


def test_an_unfinished_declaration_in_old_data_does_not_abort_the_migration(company):
    job = JobPostFactory(
        company=company, description="<p>a</p><![x>", requirements="plain <![x> text"
    )
    assert run_forward() == 1
    assert raw(job)["description"] == "<p>a</p>"
    assert raw(job)["requirements"] == "<p>plain &lt;![x&gt; text</p>"
    run_back()
    assert raw(job)["requirements"] == "plain <![x> text"


def test_text_with_nothing_visible_becomes_empty(company):
    job = JobPostFactory(company=company, description="\u200b\u200b", responsibilities="x")
    assert run_forward() == 1
    assert raw(job) == {"description": "", "responsibilities": "<p>x</p>", "requirements": ""}
